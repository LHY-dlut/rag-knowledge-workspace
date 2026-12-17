import hashlib
import json
import time
from typing import Any, Literal, TypedDict

from langchain_core.tools import StructuredTool
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.check_protocol import answer_citation_coverage, answer_year_binding, check_retry_feedback
from app.check_scope import validate_check_scope
from app.evidence_protocol import bind_decision, evidence_spans, prepare_citations
from app.mcp_tools import call_mcp_tool
from app.metadata import direct_grade, parse_filters
from app.models import AgentStep, Document, KnowledgeBase, PromptTemplate, ToolDefinition
from app.observability import record_span
from app.providers import CheckProtocolError, GradeProtocolError, ModelProvider
from app.retrieval import AdvancedRetrieverPipeline
from app.schemas import (
    EvidenceReview,
    GradeAnswerBindingDecision,
    GradeBindingDecision,
    GradeDecision,
    Judgment,
    MetadataFilter,
    ResearchPlan,
    RetrievalConfig,
    RetrievalResult,
    RewriteDecision,
)
from app.strategies import expanded_queries
from app.temporal_binding import answer_year_predicate_binding
from app.tools import ARGUMENTS, HANDLERS, PREFIXES, SEARCH_TOOL, TOOL_SPECS, SearchArguments

FALLBACK_ANSWER = (
    "资料库中暂无足够依据回答这个问题。请补充相关文档，或把问题限定到已上传资料的范围。"
)


class GraphState(TypedDict, total=False):
    run_id: str
    owner_id: str
    kb: KnowledgeBase
    query: str
    standalone_query: str
    queries: list[str]
    hypothetical_document: str
    history: list[dict[str, str]]
    filters: MetadataFilter
    mode: Literal["agent", "rag"]
    route: Literal["knowledge", "calculator", "current_time", "days_between", "convert_unit"]
    worker: str
    reason: str
    tool_transport: str
    grade_policy: dict
    applied_filters: dict
    research_questions: list[str]
    evidence_review: dict
    memory_keys: list[str]
    tool_arguments: dict[str, Any]
    grade_retries: int
    check_retries: int
    check_protocol_retries: int
    light_check_phase_calls: int
    light_invalid_outputs: int
    generation_attempt: int
    retrieval: RetrievalResult
    retrieval_reuse: dict[str, Any]
    grade: GradeDecision
    grade_binding: GradeBindingDecision | GradeAnswerBindingDecision
    check: Judgment
    draft: str
    answer: str
    feedback: str
    rejected: bool
    step_ordinal: int
    grade_retry_allowed: bool
    check_retry_allowed: bool
    check_protocol_retry_allowed: bool
    application_prompt: str
    fallback_answer: str
    grade_protocol: dict
    citation_protocol: dict
    protocol_feedback: str | dict


def citation_check(answer: str, sources: list[dict]) -> Judgment:
    _, audit = prepare_citations(answer, sources)
    passed = audit["passed"]
    return Judgment(
        passed=passed,
        reason="引用 ID 合法" if passed else "引用协议失败:" + ",".join(audit["failure_types"]),
    )


def bind_grade_evidence(decision: GradeDecision, sources: list[dict]) -> GradeDecision:
    """Validate attribution; semantic subject/property matching belongs to the model."""
    return bind_decision(decision, sources)[0]


async def validate_grade_support(
    provider, decision: GradeDecision, sources: list[dict], query: str
):
    decision = bind_grade_evidence(decision, sources)
    if not decision.passed:
        return decision, None
    if decision.support == "supported_answer":
        # Real providers advertise the additional semantic gate. Demo and
        # interface-only stubs retain their explicitly unverified simulation.
        if not getattr(provider, "supports_answer_binding", False):
            return decision, None
        schema, task = GradeAnswerBindingDecision, "grade_answer_binding"
    else:
        schema, task = GradeBindingDecision, "grade_binding"
    binding = await provider.structured(
        schema,
        task,
        {
            "query": query,
            "sources": sources,
            "evidence": [item.model_dump() for item in decision.evidence],
            "answer_scope": decision.answer_scope,
        },
    )
    if not binding.passed:
        decision = GradeDecision(passed=False, support="insufficient", reason=binding.reason)
    return decision, binding


class RAGAgent:
    def __init__(
        self,
        provider: ModelProvider,
        retriever: AdvancedRetrieverPipeline,
        *,
        check_policy: Literal["strict", "light"] = "strict",
        tool_transport: Literal["local", "mcp"] = "local",
    ):
        if check_policy not in {"strict", "light"}:
            raise ValueError("Unknown check policy")
        if tool_transport not in {"local", "mcp"}:
            raise ValueError("未知工具传输方式")
        self.tool_transport = tool_transport
        self.check_policy = check_policy
        self.provider, self.retriever = provider, retriever
        retrieval = StateGraph(GraphState)
        for name in ("rewrite", "planner_agent", "retrieve", "analyst_agent", "grade"):
            retrieval.add_node(name, self._wrap(name, getattr(self, name)))
        retrieval.add_edge(START, "rewrite")
        retrieval.add_conditional_edges(
            "rewrite",
            lambda state: (
                "planner_agent"
                if (
                    state["mode"] == "agent"
                    and state["kb"].config.get("multi_agent")
                    and "research_questions" not in state
                )
                else "retrieve"
            ),
            ["planner_agent", "retrieve"],
        )
        retrieval.add_edge("planner_agent", "retrieve")
        retrieval.add_conditional_edges(
            "retrieve",
            lambda state: (
                "analyst_agent"
                if "research_questions" in state and "evidence_review" not in state
                else "grade"
            ),
            ["analyst_agent", "grade"],
        )
        retrieval.add_conditional_edges(
            "analyst_agent",
            lambda state: "retrieve" if state["evidence_review"]["search_again"] else "grade",
            ["retrieve", "grade"],
        )
        retrieval.add_edge("grade", END)

        tools = StateGraph(GraphState)
        tools.add_node("authorize", self._wrap("authorize", self.authorize))
        tools.add_node("tool", self._wrap("tool", self.tool))
        tools.add_edge(START, "authorize")
        tools.add_edge("authorize", "tool")
        tools.add_edge("tool", END)

        graph = StateGraph(GraphState)
        graph.add_node("route", self._wrap("route", self.prepare_route))
        graph.add_node("retrieval_worker", retrieval.compile())
        graph.add_node("tool_worker", tools.compile())
        for name in ("supervisor", "generate", "check", "fallback"):
            graph.add_node(name, self._wrap(name, getattr(self, name)))
        graph.add_edge(START, "route")
        graph.add_edge("route", "supervisor")
        graph.add_conditional_edges(
            "supervisor",
            lambda state: state["worker"],
            ["retrieval_worker", "tool_worker", "generate", "fallback"],
        )
        graph.add_edge("retrieval_worker", "supervisor")
        graph.add_edge("tool_worker", END)
        graph.add_edge("generate", "check")
        graph.add_conditional_edges("check", self._after_check)
        graph.add_edge("fallback", END)
        self.graph = graph.compile()

    async def prepare_route(self, state: GraphState):
        config = RetrievalConfig.model_validate(state["kb"].config)
        query, filters = state["query"], state["filters"]
        if config.structured_filters:
            query, filters = parse_filters(query, filters)
        constraints = filters.model_dump(exclude_defaults=True)
        if constraints or state.get("memory_keys"):
            # Scoped questions and remembered topics must stay in knowledge retrieval.
            return {
                "query": query,
                "filters": filters,
                "applied_filters": constraints,
                "memory_keys": state.get("memory_keys", []),
                "route": "knowledge",
            }
        return await self.route(state)

    async def supervisor(self, state: GraphState):
        """Dispatch once per decision. Workers cannot increase their retry budgets."""
        if state["route"] != "knowledge":
            return {"worker": "tool_worker", "reason": "校验工具权限与参数"}
        if "grade" not in state:
            return {"worker": "retrieval_worker", "reason": "在授权资料中查找依据"}
        action = self._after_grade(state)
        if action == "generate":
            return {"worker": "generate", "reason": "已找到可引用的证据"}
        if action == "rewrite":
            return {"worker": "retrieval_worker", "reason": "证据不足，重新检查检索计划"}
        return {"worker": "fallback", "reason": "证据不足，停止重试"}

    def _after_grade(self, state: GraphState):
        if state["grade"].passed:
            return "generate"
        return "rewrite" if state["grade_retry_allowed"] else "fallback"

    def _wrap(self, name, function):
        async def node(state: GraphState):
            writer = get_stream_writer()
            ordinal = state.get("step_ordinal", 0) + 1
            summary = {
                "query": state.get("standalone_query", state["query"]),
                "grade_retries": state.get("grade_retries", 0),
                "check_retries": state.get("check_retries", 0),
                "check_protocol_retries": state.get("check_protocol_retries", 0),
            }
            step = await AgentStep.create(
                run_id=state["run_id"],
                node=name,
                ordinal=ordinal,
                status="running",
                input_summary=summary,
            )
            writer(
                {
                    "event": "agent_step",
                    "data": {
                        "node": name,
                        "status": "running",
                        "input": summary,
                        "ordinal": ordinal,
                        "step_id": step.id,
                    },
                }
            )
            started = time.perf_counter()
            status = "failed"
            try:
                update = await function(state)
                output = self._summary(update)
                elapsed = round((time.perf_counter() - started) * 1000)
                await AgentStep.filter(id=step.id).update(
                    status="completed", output_summary=output, elapsed_ms=elapsed
                )
                writer(
                    {
                        "event": "agent_step",
                        "data": {
                            "node": name,
                            "ordinal": ordinal,
                            "step_id": step.id,
                            "status": "completed",
                            "output": output,
                            "elapsed_ms": elapsed,
                        },
                    }
                )
                status = "completed"
                return {**update, "step_ordinal": ordinal}
            except BaseException as exc:
                await AgentStep.filter(id=step.id).update(
                    status="failed",
                    elapsed_ms=round((time.perf_counter() - started) * 1000),
                    output_summary={"error_type": type(exc).__name__},
                )
                raise
            finally:
                await record_span(
                    run_id=state["run_id"],
                    node=name,
                    ordinal=ordinal,
                    elapsed_ms=round((time.perf_counter() - started) * 1000),
                    status=status,
                )

        return node

    @staticmethod
    def _summary(update: dict) -> dict:
        output: dict[str, Any] = {}
        for key, value in update.items():
            if isinstance(value, RetrievalResult):
                output[key] = {
                    "candidate_count": len(value.candidates),
                    "source_count": len(value.sources),
                    **value.diagnostics,
                }
            elif isinstance(value, (Judgment, GradeBindingDecision, GradeAnswerBindingDecision)):
                output[key] = value.model_dump()
            elif key in {"draft", "answer"}:
                output[f"{key}_chars"] = len(value)
            elif isinstance(value, (str, bool, int, list, dict)):
                output[key] = value
        return output

    async def route(self, state: GraphState):
        if state["mode"] == "rag":
            return {"route": "knowledge"}
        disabled = set(
            await ToolDefinition.filter(owner_id=state["owner_id"], enabled=False).values_list(
                "name", flat=True
            )
        )
        tools = [SEARCH_TOOL] + [t for t in TOOL_SPECS if t["function"]["name"] not in disabled]
        decision = await self.provider.route(state["query"], state.get("history", []), tools)
        calls = decision.get("tool_calls", [])
        if len(calls) != 1:
            # Conservative fact router: direct model content never bypasses grounding.
            return {"route": "knowledge"}
        fn = calls[0]["function"]
        arguments = json.loads(fn["arguments"])
        if fn["name"] in ARGUMENTS and fn["name"] not in disabled:
            arguments = ARGUMENTS[fn["name"]].model_validate(arguments).model_dump()
            return {"route": fn["name"], "tool_arguments": arguments}
        if fn["name"] == "search_knowledge":
            arguments = SearchArguments.model_validate(arguments)
            config = RetrievalConfig.model_validate(state["kb"].config)
            query = arguments.query if config.query_rewrite else state["query"]
            return {"route": "knowledge", "standalone_query": query}
        raise ValueError("模型选择了未注册的工具")

    async def authorize(self, state: GraphState):
        name = state["route"]
        schema = ARGUMENTS.get(name)
        if schema is None or await ToolDefinition.exists(
            owner_id=state["owner_id"], name=name, enabled=False
        ):
            raise ValueError("工具未注册或已停用")
        return {
            "tool_arguments": schema.model_validate(state["tool_arguments"]).model_dump(),
            "tool_transport": self.tool_transport,
        }

    async def tool(self, state: GraphState):
        name, arguments = state["route"], state["tool_arguments"]
        if self.tool_transport == "mcp":
            result = await call_mcp_tool(name, arguments)
        elif name in HANDLERS:
            result = HANDLERS[name](**arguments)
        else:
            raise ValueError("工具未注册")
        prefix = PREFIXES[name]
        return {"answer": prefix + result, "rejected": False, "tool_transport": self.tool_transport}

    @staticmethod
    def _research_queries(query, questions, variants, followup=""):
        # Keep the accepted follow-up and subquestions on later Grade retries.
        # An unchanged rewrite must not discard the plan and force another search.
        ordered = [query, followup, *questions, *variants]
        return list(dict.fromkeys(text.strip() for text in ordered if text.strip()))[:4]

    async def rewrite(self, state: GraphState):
        config = RetrievalConfig.model_validate(state["kb"].config)
        query = (
            state.get("standalone_query", state["query"])
            if config.query_rewrite
            else state["query"]
        )
        if not config.query_rewrite and not config.multi_query and not config.hyde:
            queries = state["queries"] if "research_questions" in state else [query]
            return {"standalone_query": query, "queries": queries, "hypothetical_document": ""}
        decision = await self.provider.structured(
            RewriteDecision,
            "rewrite",
            {
                "query": query,
                "history": state.get("history", []),
                "feedback": state.get("feedback", ""),
                "resolve_coreference": config.query_rewrite,
                "multi_query": config.multi_query,
                "generate_hyde": config.hyde,
            },
        )
        standalone = decision.standalone_query if config.query_rewrite else query
        queries = expanded_queries(state["query"], standalone, decision.queries, config.multi_query)
        if "research_questions" in state:
            queries = self._research_queries(
                standalone,
                state["research_questions"],
                queries,
                state.get("evidence_review", {}).get("followup", ""),
            )
        return {
            "standalone_query": standalone,
            "queries": queries,
            "hypothetical_document": decision.hypothetical_document if config.hyde else "",
        }

    async def planner_agent(self, state: GraphState):
        """Decompose once. The user question remains the target of Grade, generation and Check."""
        query = state.get("standalone_query", state["query"])
        plan = await self.provider.structured(ResearchPlan, "research_plan", {"query": query})
        questions = list(
            dict.fromkeys(q.strip() for q in plan.questions if q.strip() and q.strip() != query)
        )
        queries = self._research_queries(query, questions, state["queries"])
        return {"research_questions": questions, "queries": queries}

    async def analyst_agent(self, state: GraphState):
        """Read this retrieval only. Request at most one new search from the shared retry budget."""
        sources = {s.source_id: s.content for s in state["retrieval"].sources}
        review = EvidenceReview(source_ids=[], followup="")
        if sources:
            review = await self.provider.structured(
                EvidenceReview,
                "evidence_review",
                {
                    "query": state.get("standalone_query", state["query"]),
                    "questions": state["research_questions"],
                    "sources": sources,
                },
            )
        valid = set(review.source_ids) <= sources.keys()
        followup = review.followup.strip()
        retries = state.get("grade_retries", 0)
        limit = RetrievalConfig.model_validate(state["kb"].config).grade_retry_limit
        search = bool(valid and followup and followup not in state["queries"] and retries < limit)
        audit = {
            "search_again": search,
            "source_ids": list(dict.fromkeys(review.source_ids)) if valid else [],
            "valid_ids": valid,
            "followup": followup if search else "",
        }
        update = {"evidence_review": audit}
        if search:
            # Never turn the retrieval agent's output into a fact, a filter or a tool command.
            update["queries"] = self._research_queries(
                state["queries"][0], state["research_questions"], state["queries"], followup
            )
            update["grade_retries"] = retries + 1
        return update

    async def _retrieval_snapshot(self, state: GraphState) -> dict:
        # The KB in state is the run's configuration snapshot, not a live row.
        # Revalidate ownership and the full ready-document set even on hits:
        # cached evidence must not hide deletion, reindexing or newly ready data.
        kb = await KnowledgeBase.filter(id=state["kb"].id, owner_id=state["owner_id"]).first()
        if kb is None:
            raise ValueError("知识库不存在或无权访问")
        documents = (
            await Document.filter(owner_id=state["owner_id"], kb_id=kb.id, status="ready")
            .order_by("id")
            .values_list(
                "id",
                "index_revision",
                "embedding_fingerprint",
                "filename",
                "file_type",
                "tags",
                "updated_at",
            )
        )
        return {"revision": kb.revision, "documents": documents}

    async def retrieve(self, state: GraphState):
        config = RetrievalConfig.model_validate(state["kb"].config)
        snapshot = await self._retrieval_snapshot(state)
        plan = {
            "run_id": state["run_id"],
            "owner_id": state["owner_id"],
            "kb_id": state["kb"].id,
            "kb_revision": state["kb"].revision,
            "live_snapshot": snapshot,
            "query": state.get("standalone_query", state["query"]),
            "queries": state["queries"],
            "hypothetical_document": state.get("hypothetical_document", "") if config.hyde else "",
            "filters": state["filters"].model_dump(),
            "config": config.model_dump(),
            "embedding_fingerprint": self.provider.fingerprint,
        }
        signature = hashlib.sha256(
            json.dumps(plan, sort_keys=True, ensure_ascii=False, default=str).encode()
        ).hexdigest()
        previous = state.get("retrieval_reuse", {})
        if previous.get("run_id") != state["run_id"]:
            previous = {}
        hit = previous.get("signature") == signature and isinstance(
            state.get("retrieval"), RetrievalResult
        )
        reuse = {
            "run_id": state["run_id"],
            "signature": signature,
            "cache_hit": hit,
            "cache_hits": previous.get("cache_hits", 0) + int(hit),
            "retrieval_calls": previous.get("retrieval_calls", 0) + int(not hit),
        }
        if hit:
            # Only the immediately preceding result lives in this graph state.
            # Grade still runs independently with the original bounded retries;
            # worker lease/cancellation and final publication checks are unchanged.
            return {"retrieval": state["retrieval"].model_copy(deep=True), "retrieval_reuse": reuse}

        async def search_knowledge(query: str) -> dict:
            result = await self.retriever.retrieve(
                owner_id=state["owner_id"],
                kb=state["kb"],
                original_query=query,
                queries=state["queries"],
                hypothetical_document=state.get("hypothetical_document", ""),
                filters=state["filters"],
            )
            return result.model_dump()

        tool = StructuredTool.from_function(
            coroutine=search_knowledge,
            name="search_knowledge",
            description="检索当前授权知识库，返回候选子块与父块证据",
            args_schema=SearchArguments,
        )
        result = await tool.ainvoke({"query": state.get("standalone_query", state["query"])})
        return {"retrieval": RetrievalResult.model_validate(result), "retrieval_reuse": reuse}

    async def grade(self, state: GraphState):
        sources = [s.model_dump() for s in state["retrieval"].sources]
        config = RetrievalConfig.model_validate(state["kb"].config)
        query = state.get("standalone_query", state["query"])
        # Do not assume a rewritten query preserved all original constraints.
        if (
            config.adaptive_grade
            and state["mode"] == "agent"
            and not state.get("grade_retries")
            and query == state["query"]
            and not state.get("history")
            and config.parent_retrieval
            and len(sources) == 1
            and all(
                c.parent_id == sources[0]["parent_id"] and c.id in sources[0]["child_ids"]
                for c in state["retrieval"].candidates
            )
            and all(
                c["parent_id"] == sources[0]["parent_id"]
                for c in state["retrieval"].diagnostics.get("fused_candidates", [])
            )
            and all(
                c["parent_id"] == sources[0]["parent_id"]
                for ranking in state["retrieval"].diagnostics.get("rankings", [])
                for c in ranking["candidates"]
            )
        ):
            exact = direct_grade(query, sources)
            if exact is not None:
                exact, protocol = bind_decision(exact, sources)
                if exact.passed and protocol["passed"]:
                    return {
                        "grade": exact,
                        "grade_protocol": protocol,
                        "grade_policy": {"decision": "direct", "reason": exact.reason},
                        "feedback": "",
                        "protocol_feedback": "",
                        "grade_retry_allowed": False,
                    }
        invalid_response = False
        if not any(s["content"].strip() for s in sources):
            judgment = GradeDecision(
                passed=False, support="insufficient", reason="没有检索到可用证据"
            )
        else:
            try:
                judgment = await self.provider.structured(
                    GradeDecision,
                    "grade",
                    {
                        "query": state.get("standalone_query", state["query"]),
                        "sources": [{**s, "evidence_spans": evidence_spans(s)} for s in sources],
                        **(
                            {"protocol_feedback": state["protocol_feedback"]}
                            if state.get("protocol_feedback")
                            else {}
                        ),
                    },
                )
            except GradeProtocolError:
                invalid_response = True
                judgment = GradeDecision(
                    passed=False,
                    support="insufficient",
                    reason="相关性判断结构无效，未获得有效证据判断；重新核对主体、属性及原文。",
                )
        judgment, protocol = bind_decision(judgment, sources)
        if invalid_response:
            protocol["failure_types"] = ["grade_response_schema_invalid"]
            protocol["grade_response"] = {
                "passed": False,
                "failure_type": "grade_response_schema_invalid",
                "error_type": "GradeProtocolError",
            }
        judgment, binding = await validate_grade_support(
            self.provider, judgment, sources, state.get("standalone_query", state["query"])
        )
        update = {
            "grade": judgment,
            "grade_policy": {
                "decision": "model" if any(s["content"].strip() for s in sources) else "empty",
                "reason": judgment.reason,
            },
            "feedback": "" if judgment.passed else judgment.reason,
            "grade_protocol": protocol,
            "protocol_feedback": protocol.get("retry_feedback", judgment.reason)
            if not protocol["passed"] and protocol.get("evidence")
            else "",
        }
        if invalid_response:
            update["protocol_feedback"] = {
                "failure_type": "grade_response_schema_invalid",
                "instruction": (
                    "上轮grade结构无效，不得沿用其结论。按本轮原文重新判断。"
                    "只返回support分类；supported_answer或supported_limitation须提供真实证据和范围；"
                    "insufficient表示缺依据，passed由后端计算。不能仅为满足结构而声称有事实支持。"
                ),
            }
        if binding is not None:
            update["grade_binding"] = binding
        # Rewriting the question cannot make a document eligible under a fixed filter.
        empty_scope = state["retrieval"].diagnostics.get("reason") == "no_ready_documents"
        limit = 0 if config.adaptive_grade and empty_scope else config.grade_retry_limit
        allowed = (
            not judgment.passed
            and state["mode"] == "agent"
            and state.get("grade_retries", 0) < limit
        )
        update["grade_retry_allowed"] = allowed
        if allowed:
            update["grade_retries"] = state.get("grade_retries", 0) + 1
        return update

    async def generate(self, state: GraphState):
        writer = get_stream_writer()
        attempt = state.get("generation_attempt", 0) + 1
        light_calls = state.get("light_check_phase_calls", 0)
        if self.check_policy == "light" and attempt > 1:
            if attempt > 2 or light_calls >= 2:
                raise ValueError("Light regeneration request budget exceeded")
            light_calls += 1
        writer({"event": "draft_start", "data": {"attempt": attempt, "verified": False}})
        template = await PromptTemplate.get_or_none(owner_id=state["owner_id"], name="generation")
        parts = []
        characters = 0
        assessment = state["grade"].model_dump()
        if state["grade"].support == "supported_answer":
            # For a direct answer, gate prose is not new evidence or a requested
            # answer. Limitation answers still receive their validated scope.
            assessment.pop("reason", None)
            assessment.pop("answer_scope", None)
        async for token in self.provider.stream_answer(
            state.get("standalone_query", state["query"]),
            [s.model_dump() for s in state["retrieval"].sources],
            json.dumps(
                {
                    "evidence_assessment": assessment,
                    "revision_feedback": state.get("feedback", ""),
                    **(
                        {"graph_paths": state["retrieval"].diagnostics["graph_paths"]}
                        if getattr(self.provider, "lexical_demo", False)
                        and state["retrieval"].diagnostics.get("graph_paths")
                        else {}
                    ),
                },
                ensure_ascii=False,
            ),
            state.get("application_prompt", template.content if template else ""),
        ):
            parts.append(token)
            characters += len(token)
            if characters > 20000:
                raise ValueError("生成答案超过字符上限")
            writer(
                {
                    "event": "draft_token",
                    "data": {"text": token, "attempt": attempt, "verified": False},
                }
            )
        result = {"draft": "".join(parts), "generation_attempt": attempt}
        if self.check_policy == "light":
            result["light_check_phase_calls"] = light_calls
        return result

    async def check(self, state: GraphState):
        if self.check_policy == "light":
            from app.light_check import check_light

            return await check_light(self.provider, state)
        sources = [s.model_dump() for s in state["retrieval"].sources]
        rendered, protocol = prepare_citations(state["draft"], sources)
        judgment = citation_check(state["draft"], sources)
        if judgment.passed:
            coverage = answer_citation_coverage(rendered)
            protocol["answer_citation_coverage"] = coverage
            if not coverage["passed"]:
                protocol["passed"] = False
                protocol["failure_types"] = coverage["failure_types"]
                excerpts = [s["quote"] for s in coverage["uncited_answer_spans"]]
                judgment = Judgment(
                    passed=False,
                    reason=(
                        "存在未被现有引用覆盖的答案片段："
                        + json.dumps(excerpts, ensure_ascii=False)[:700]
                        + "。引用不能跨空行；删除非必要引言或为陈述提供真实相邻引用后重新生成。"
                        "若引用后还留有动作或结论，应重新生成完整陈述并把对应真实引用放在该陈述末尾，"
                        "不要只在数字或名词后提前标记引用。"
                        "不得补造引用；引用完整后仍需独立事实核验。"
                    ),
                )
        if judgment.passed:
            binding = answer_year_binding(rendered, sources)
            protocol["answer_year_binding"] = binding
            if not binding["passed"]:
                protocol["passed"] = False
                protocol["failure_types"] = binding["failure_types"]
                years = json.dumps(
                    [
                        {"year": v["year"], "cited": v["cited_source_ids"]}
                        for v in binding["unsupported_years"]
                    ],
                    ensure_ascii=False,
                )
                judgment = Judgment(
                    passed=False,
                    reason=(
                        "答案断言的年份在被引用的原文中找不到："
                        + years[:700]
                        + "。原文未标明年份时不得把问题里的年份回写进答案。"
                        "请删去无原文依据的年份、改用原文真正写出的时间表述，"
                        "或为含年份的陈述提供确实包含该年份的引用来源；"
                        "若证据本身无法回答该年份的问题，应当拒答而不是补一个年份。"
                    ),
                )
        if judgment.passed:
            try:
                judgment = await self.provider.structured(
                    Judgment,
                    "check",
                    {
                        "query": state.get("standalone_query", state["query"]),
                        "answer": rendered,
                        "sources": sources,
                        "evidence_assessment": state["grade"].model_dump(),
                    },
                )
                # Source-side projections depend only on the source text and one
                # span, so they are reused across this run's regenerations.
                # Answer-side and grounded-relation checks still run every round
                # because the draft changed.
                from app.projection_cache import run_cache

                judgment, scope_review = await validate_check_scope(
                    self.provider,
                    judgment,
                    rendered,
                    sources,
                    state.get("standalone_query", state["query"]),
                    source_projection_cache=run_cache(state.get("run_id") or state["query"]),
                )
                if scope_review is not None:
                    protocol["scope_review"] = scope_review
                if judgment.passed and getattr(
                    self.provider, "supports_check_source_predicate_parts", False
                ):
                    temporal = answer_year_predicate_binding(rendered, sources, scope_review)
                    protocol["answer_year_predicate_binding"] = temporal
                    if not temporal["passed"]:
                        protocol["passed"] = False
                        protocol["failure_types"] = temporal["failure_types"]
                        judgment = Judgment(
                            passed=False,
                            reason=(
                                "答案年份未绑定到当前事实的主证据与同句数值："
                                + json.dumps(temporal["unsupported_years"], ensure_ascii=False)[
                                    :600
                                ]
                                + "。请仅保留能由同一事实证据支持的年份；"
                                "若证据没有所问时间范围，应限定回答或拒答。"
                            ),
                        )
            except CheckProtocolError:
                # An invalid check is neither evidence nor permission to publish.
                # It is also not evidence against the draft: a protocol failure
                # says nothing about support, so the unchanged draft is verified
                # again instead of being replaced or rejected. Network/budget
                # failures remain ProviderError and keep their terminal handling.
                limit = RetrievalConfig.model_validate(
                    state["kb"].config
                ).check_protocol_retry_limit
                attempted = state.get("check_protocol_retries", 0)
                allowed = attempted < limit
                protocol["check_response"] = {
                    "passed": False,
                    "failure_type": "check_response_schema_invalid",
                    "error_type": "CheckProtocolError",
                    "attempts": attempted + 1,
                    "protocol_retry_allowed": allowed,
                }
                if allowed:
                    return {
                        "citation_protocol": protocol,
                        "check_protocol_retries": attempted + 1,
                        "check_protocol_retry_allowed": True,
                    }
                judgment = Judgment(
                    passed=False,
                    reason="核验结构无效，草稿不可发布；重新生成有明确出处的事实陈述后再核验。",
                )
        if judgment.passed:
            return {
                "check": judgment,
                "answer": rendered,
                "draft": rendered,
                "citation_protocol": protocol,
                "check_protocol_retry_allowed": False,
                "rejected": False,
            }
        if protocol["passed"]:
            protocol["semantic_support"] = {
                "passed": False,
                "failure_type": "check_response_schema_invalid"
                if "check_response" in protocol
                else "citation_fact_support_failed",
                "reason": judgment.reason,
            }
        get_stream_writer()({"event": "draft_reset", "data": {"reason": judgment.reason}})
        limit = RetrievalConfig.model_validate(state["kb"].config).check_retry_limit
        allowed = state["mode"] == "agent" and state.get("check_retries", 0) < limit
        return {
            "check": judgment,
            "citation_protocol": protocol,
            "check_retries": state.get("check_retries", 0) + int(allowed),
            "check_retry_allowed": allowed,
            "check_protocol_retry_allowed": False,
            "feedback": check_retry_feedback(judgment),
            "draft": "",
        }

    def _after_check(self, state: GraphState):
        check = state.get("check")
        if check is not None and check.passed:
            return END
        if state.get("check_protocol_retry_allowed"):
            # Re-verify the same untouched draft; never regenerate for a
            # protocol failure, which is not a verdict about support.
            return "check"
        return "generate" if state["check_retry_allowed"] else "fallback"

    async def fallback(self, state: GraphState):
        get_stream_writer()({"event": "draft_reset", "data": {"reason": "证据校验未通过"}})
        return {
            "answer": state.get("fallback_answer", FALLBACK_ANSWER),
            "draft": "",
            "rejected": True,
        }
