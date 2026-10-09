"""Expose existing output requirements; never validate or repair model results."""

from app.answer_parts import required_fragment_ids


def check_output_contract(task: str, payload: dict, schema: dict) -> dict:
    if task == "check_grounded_relations":
        fields = schema["$defs"]["GroundedRelation"]["properties"]
        return {
            "expected_answer_span_id": payload["focus_answer_span_id"],
            "expected_predicate_id": payload["focus_predicate_id"],
            "checks_count": 1,
            "relation_values": list(fields["subject_predicate_preserved"]["enum"]),
            "reason_max_characters": fields["reason"]["maxLength"],
            "reason_target_characters": 80,
            "semantic_support_not_prejudged": True,
            "fact_evidence_field": "source_predicate_ids",
            "scope_context_field": "context_source_predicate_ids",
            "allowed_source_predicate_ids": [
                p["source_predicate_id"] for p in payload["source_predicates"]
            ],
            "primary_evidence_required_roles_disjoint": True,
            "evidence_positions_bound_by_backend": True,
            "model_must_not_output_evidence_or_quote": True,
        }
    if task == "check_answer_predicate_parts":
        fragments, content = payload["answer_fragments"], payload["answer"]
        identity = {"expected_answer_span_id": payload["focus_answer_span_id"]}
    elif task in {"check_source_predicate_parts", "check_source_predicate_window"}:
        fragments, content = payload["source_fragments"], payload["source_text"]
        identity = {"expected_source_id": payload["source_id"]}
        if task == "check_source_predicate_window":
            identity["expected_source_window_id"] = payload["focus_source_window"]["window_id"]
        else:
            identity["expected_source_span_id"] = payload["focus_source_span"]["span_id"]
    else:
        raise ValueError("Unsupported output contract task")
    fields = schema["$defs"]["AnswerRangePredicate"]["properties"]
    modes = list(fields["mode"]["enum"])
    voices = list(fields["voice"]["enum"])
    # 两个字段描述的是不同维度，枚举互不相同：opinion 只是 voice 的取值之一，
    # 不是 mode 的取值。这里只说明各自描述什么并给可区分二者的合法组合，
    # 不建立任何 opinon->asserted 之类的映射，也不改动枚举与默认值。
    combinations = [
        row
        for row in (
            {"mode": "asserted", "voice": "fact", "when": "资料明确叙述的具体肯定或否定事实"},
            {"mode": "future", "voice": "opinion", "when": "明确归属的预测或预期"},
            {"mode": "planned", "voice": "fact", "when": "尚待实行的明确主体意图计划"},
            {"mode": "suggestion", "voice": "suggestion", "when": "明确建议动作或建议内容"},
            {"mode": "document_limitation", "voice": "fact", "when": "资料本身未记载或依据不足"},
        )
        # 枚举若变动，示例随之过滤掉，绝不让契约出现枚举外的取值，
        # 也不在核验路径上抛异常。
        if row["mode"] in modes and row["voice"] in voices
    ]
    return {
        **identity,
        "required_fragment_ids": required_fragment_ids(fragments, content),
        "mode_allowed_values": modes,
        "voice_allowed_values": voices,
        "mode_and_voice_are_separate_fields": True,
        "mode_describes": "该关系的情态与时间性：是否已被断言发生、将来、计划、可能、许可、讨论、建议，或资料未载",
        "voice_describes": "同一关系的内容归属：具体事实、明确归属的观点或预测、明确建议",
        "mode_and_voice_are_independent_dimensions": True,
        "opinion_is_a_voice_value_not_a_mode_value": "opinion" in voices and "opinion" not in modes,
        "mode_voice_legal_combinations": combinations,
        # fragment_ids 是注册表选项，predicate_id 不是：它是模型自造的局部标识，
        # 只受格式约束。这里复述 wire schema 里已有的 pattern，不新增也不放宽校验，
        # 与 mode/voice 的允许值同源，避免契约与实现漂移。
        "predicate_id_pattern": fields["predicate_id"]["pattern"],
        "predicate_id_max_characters": fields["predicate_id"]["maxLength"],
        "predicate_id_is_model_generated_local_label": True,
        "predicate_id_is_not_a_registry_option": True,
        "predicate_id_legal_examples": ["P1", "P2"],
        "reason_max_characters": fields["reason"]["maxLength"],
        "reason_target_characters": 80,
        "semantic_support_not_prejudged": True,
    }
