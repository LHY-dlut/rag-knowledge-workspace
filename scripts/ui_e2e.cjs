/* Optional browser QA. npm install playwright; npx playwright install chromium.
   PLAYWRIGHT_MODULE / CHROMIUM_MODULE are optional executor overrides. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium: playwright } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const launchOptions = { headless: true };
  if (process.env.PLAYWRIGHT_CHANNEL) launchOptions.channel = process.env.PLAYWRIGHT_CHANNEL;
  if (process.env.CHROMIUM_MODULE) {
    const module = require(process.env.CHROMIUM_MODULE);
    const binary = module.default || module;
    launchOptions.executablePath = await binary.executablePath();
    launchOptions.args = binary.args;
  }
  const browser = await playwright.launch(launchOptions);
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'zh-CN' });
  const page = await context.newPage();
  const errors = [];
  const output = process.env.UI_ARTIFACT_DIR || 'artifacts';
  // 演示模型响应是即时的；真实百炼单题实测 60–190 秒，硬编码 15 秒必然超时。
  // 默认保持原值以不改变既有验收口径，真实模型联调时用 UI_TIMEOUT_MS 调大。
  const T = Number(process.env.UI_TIMEOUT_MS || 15000);
  const T_LONG = Number(process.env.UI_TIMEOUT_MS || 20000);
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push(e.message));
  try {
    await page.goto(process.env.UI_BASE_URL || 'http://127.0.0.1:5173');
    const username = process.env.UI_OFFLINE_EXTRAS === '1' ? 'inkseek_' + Date.now().toString().slice(-5) : `ui_${Date.now()}`;
    await page.getByPlaceholder('至少 3 位字母、数字或下划线').fill(username);
    await page.getByPlaceholder('至少 8 位').fill('ui-test-password-123');
    await page.getByRole('button', { name: '创建账号', exact: true }).click();
    await page.getByRole('button', { name: '＋ 创建知识库', exact: true }).click();
    await page.getByPlaceholder('知识库名称', { exact: true }).fill('员工手册');
    await page.getByRole('button', { name: '创建', exact: true }).click();
    const nav = name => page.locator('nav button').filter({ hasText: name }).click();
    await nav('文档与片段');
    await page.getByRole('button', { name: '载入示例', exact: true }).click();
    await page.getByText('ready', { exact: true }).waitFor({ timeout: T });
    fs.mkdirSync(output, { recursive: true });
    await page.screenshot({ path: path.join(output, 'ui_documents.png'), fullPage: true });
    await nav('知识问答');
    await page.getByRole('button', { name: '出差报销申请需要几天内提交？ ↗', exact: true }).click();
    await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
    await page.locator('.message.assistant .answer-text').filter({ hasText: '7天' }).waitFor({ timeout: T });
    await page.getByRole('button', { name: '发送 ↗', exact: true }).waitFor();
    const answer = page.locator('.message.assistant').last();
    await answer.getByRole('button', { name: '查看原文 [S1]', exact: true }).first().click();
    const source = answer.locator('details.citation[open]').filter({ hasText: '差旅与休假制度.md' });
    await source.locator('p').filter({ hasText: '7天内提交报销申请' }).waitFor();
    if (process.env.UI_OFFLINE_EXTRAS === '1') {
      await source.locator('mark').filter({ hasText: '7天内提交报销申请' }).waitFor();
    }
    await page.screenshot({ path: path.join(output, 'ui_chat.png'), fullPage: true });
    await source.locator('summary').click();
    // Real browser refresh retains tab login and accepted history.
    await page.reload();
    await page.locator('.history-item').first().waitFor();
    await page.locator('.history-item').first().click();
    await page.locator('.message.assistant .answer-text').filter({ hasText: '7天' }).waitFor();
    await page.getByPlaceholder('输入问题，Ctrl / ⌘ + Enter 发送').fill('报销申请需要几天内提交？');
    await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
    await page.locator('.draft-box').waitFor();
    await page.getByRole('button', { name: '停止生成', exact: true }).click();
    await page.locator('.draft-box').waitFor({ state: 'hidden' });
    await page.getByRole('button', { name: '发送 ↗', exact: true }).waitFor();
    assert.ok((await page.locator('.message.assistant').last().textContent()).includes('已停止'));
    // Disconnect via page reload while the independent worker keeps running.
    await page.getByPlaceholder('输入问题，Ctrl / ⌘ + Enter 发送').fill('报销申请需要几天内提交？');
    await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
    await page.locator('.draft-box').waitFor();
    await page.reload();
    await page.getByRole('button', { name: '停止生成', exact: true }).waitFor({ timeout: T });
    await page.getByRole('button', { name: '停止生成', exact: true }).waitFor({ state: 'hidden', timeout: T });
    await page.getByRole('button', { name: '发送 ↗', exact: true }).waitFor();
    assert.ok((await page.locator('.message.assistant .answer-text').last().textContent()).includes('7天'));
    assert.equal(await page.locator('.step .running').count(), 0);
    assert.equal(await page.locator('.draft-box').count(), 0);
    await page.screenshot({ path: path.join(output, 'ui_recovery.png'), fullPage: true });
    await page.getByRole('button', { name: '查看完整记录', exact: true }).click();
    await page.locator('.el-drawer .trace-list').getByText('supervisor', { exact: true }).first().waitFor();
    await page.screenshot({ path: path.join(output, 'ui_trace.png'), fullPage: true });
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: '新对话', exact: true }).click();
    await page.locator('.chat-panel .el-select').nth(2).click();
    await page.getByRole('option', { name: '引用报告', exact: true }).click();
    await page.getByRole('button', { name: '出差报销申请需要几天内提交？ ↗', exact: true }).click();
    await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
    await page.locator('.artifact-review').waitFor({ timeout: T });
    assert.equal(await page.locator('.artifact-card').count(), 0);
    await page.locator('.message.assistant').last().getByRole('button', { name: '查看原文 [S1]' }).first().click();
    await page.mouse.move(0, 0);
    await page.screenshot({ path: path.join(output, 'ui_review.png'), fullPage: true, animations: 'disabled' });
    await page.reload();
    await page.locator('.artifact-review').waitFor({ timeout: T });
    await page.getByRole('button', { name: '确认保存', exact: true }).click();
    await page.locator('.artifact-card').waitFor({ timeout: T });
    assert.equal(await page.locator('.artifact-card').count(), 1);
    await nav('检索调试');
    await page.getByPlaceholder('输入查询，查看召回结果').fill('报销申请');
    await page.getByRole('button', { name: '运行检索', exact: true }).click();
    await page.getByRole('heading', { name: '最终证据上下文', exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'ui_retrieval.png'), fullPage: true });
    await nav('检索策略');
    assert.equal(await page.getByRole('switch').count(), 10);
    for (const name of ['多智能体协作', '关系图检索']) {
      const control = page.locator('.switch-item').filter({ has: page.getByRole('switch', { name }) });
      await control.locator('.el-switch').waitFor();
      assert.equal(await control.getByRole('switch').getAttribute('aria-checked'), 'false');
    }
    await nav('质量评测');
    await page.getByRole('button', { name: '运行评测', exact: true }).click();
    await page.getByRole('heading', { name: '质量指标', exact: true }).waitFor({ timeout: T_LONG });
    await page.locator('.metric-chart canvas').waitFor();
    await page.screenshot({ path: path.join(output, 'ui_evaluation.png'), fullPage: true });
    // Explicitly mocked UI failure payload; backend Judge failure has separate pytest coverage.
    await page.route('**/api/evaluations', async route => {
      if (route.request().method() !== 'POST') return route.continue();
      await route.fulfill({ json: { data: { status: 'partial_missing', metrics: {
        context_recall: null, context_precision: null, faithfulness: null, answer_relevancy: null },
        decision_counts: { matched: 0, mismatched: 0, protocol_errors: 1, unscored: 1 },
        results: [
          { question: 'Judge 故障样本', status: 'missing', metrics: { context_recall: null, faithfulness: null } },
          { question: '引用缺失样本', status: 'passed', answerable: false, decision_correct: null,
            decision_error: 'citation_invalid', metrics: { rejected: true } }
        ] } } });
    });
    await page.getByRole('button', { name: '运行评测', exact: true }).click();
    await page.getByText('部分评测或 Judge 失败，缺失指标不计入均值。').waitFor();
    await page.getByText('Judge 故障样本', { exact: true }).waitFor();
    await page.getByText(/技术拒答 1 题/).waitFor();
    await page.getByText(/应拒答 \/ 技术拒答 · 引用缺失、格式或编号无效，未判定/).waitFor();
    await page.screenshot({ path: path.join(output, 'ui_missing_judge.png'), fullPage: true });
    await page.unroute('**/api/evaluations');

    await page.getByRole('button', { name: '三档策略对比', exact: true }).click();
    await page.getByRole('heading', { name: '三档策略对比', exact: true }).waitFor({ timeout: T_LONG });
    await page.screenshot({ path: path.join(output, 'ui_comparison.png'), fullPage: true });
    await page.getByRole('button', { name: '从文档生成 5 条', exact: true }).click();
    await page.getByRole('button').filter({ hasText: 'document_generated' }).waitFor({ timeout: T_LONG });
    await nav('应用管理');
    await page.getByRole('button', { name: '创建应用', exact: true }).click();
    await page.getByPlaceholder('应用名称', { exact: true }).fill('制度客服');
    await page.getByRole('button', { name: '保存应用', exact: true }).click();
    await page.getByText('制度客服', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'ui_applications.png'), fullPage: true });
    await nav('知识问答');
    await page.locator('.chat-panel .el-select').first().click();
    await page.getByRole('option', { name: '制度客服', exact: true }).click();
    await page.getByRole('button', { name: '出差报销申请需要几天内提交？ ↗', exact: true }).click();
    await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
    await page.getByRole('button', { name: '有帮助', exact: true }).waitFor({ timeout: T });
    await page.getByRole('button', { name: '没有帮助', exact: true }).click();
    await nav('对话反馈');
    await page.getByRole('button', { name: '订正为测评样本', exact: true }).click();
    await page.getByPlaceholder('正确的标准答案', { exact: true }).fill('7天内提交报销申请');
    await page.getByPlaceholder('原子事实 JSON 数组，例如 ["保修期为24个月"]', { exact: true }).fill('["7天内提交报销申请"]');
    await page.getByRole('button', { name: '保存测评样本', exact: true }).click();
    await page.getByText('人工标准答案已保存为测评样本', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'ui_feedback.png'), fullPage: true });
    await page.getByRole('button', { name: '运行回归', exact: true }).click();
    await page.getByText(/反馈回归 · /).waitFor({ timeout: T_LONG });
    await page.getByText(/符合预期/).first().waitFor({ timeout: T_LONG });
    await nav('模型配置');
    await page.getByRole('button', { name: '测试三类模型', exact: true }).click();
    await page.getByText(/embedding_dimensions/).waitFor({ timeout: T });
    await nav('文档与片段');
    const readyRevision = page.waitForResponse(async response => {
      if (!response.url().endsWith('/documents') || response.status() !== 200) return false;
      const body = await response.json();
      return body.data.some(d => d.status === 'ready' && d.index_revision === 2);
    }, { timeout: T_LONG });
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'),
      page.getByRole('button', { name: '覆盖文件', exact: true }).click()]);
    await chooser.setFiles({ name: '新版制度.md', mimeType: 'text/markdown',
      buffer: Buffer.from('公司差旅政策规定，员工出差后必须在14天内提交报销申请。') });
    await readyRevision;
    await page.getByRole('button', { name: '片段', exact: true }).click();
    await page.getByText('公司差旅政策规定，员工出差后必须在14天内提交报销申请。', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(output, 'ui_replacement.png'), fullPage: true });
    const extra = [];
    if (process.env.UI_OFFLINE_EXTRAS === '1') {
      await page.locator('.sidebar-footer').filter({ hasText: '演示模式' }).waitFor();
      await page.keyboard.press('Escape');
      await nav('质量评测');
      await page.locator('.code-input textarea').fill('[{"question":"仅限员工手册"}]');
      await nav('文档与片段');
      await page.getByRole('button', { name: '＋ 创建知识库', exact: true }).click();
      await page.getByPlaceholder('知识库名称', { exact: true }).fill('项目手册');
      await page.getByRole('button', { name: '创建', exact: true }).click();
      await page.locator('.sidebar').getByText('项目手册', { exact: true }).waitFor();
      await nav('质量评测');
      assert.doesNotMatch(await page.locator('.code-input textarea').inputValue(), /仅限员工手册/);
      extra.push('evaluation_draft_isolation');
      await nav('文档与片段');
      await page.getByPlaceholder('新文档标签，可选，逗号分隔').fill('产品');
      const [upload] = await Promise.all([page.waitForEvent('filechooser'),
        page.getByRole('button', { name: '＋ 上传文档', exact: true }).click()]);
      await upload.setFiles(path.resolve(__dirname, '../examples/星河项目.md'));
      await page.getByText('产品', { exact: true }).waitFor();
      await page.getByText('ready', { exact: true }).waitFor({ timeout: T });
      await nav('检索策略');
      for (const title of ['自适应证据判断', '问题前缀筛选']) {
        await page.locator('.switch-item').filter({ hasText: title }).locator('.el-switch').click();
      }
      await page.getByRole('button', { name: '保存策略' }).click();
      await page.getByText('策略已保存', { exact: true }).waitFor();
      await nav('知识问答');
      await page.locator('.chat-panel .el-select').nth(1).click();
      await page.getByRole('option', { name: 'Agent 循环', exact: true }).click();
      await page.locator('.chat-panel textarea').fill('标签:产品 类型:md 文件:星河 星河项目的代号是什么？');
      await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
      await page.locator('.message.assistant .answer-text').filter({ hasText: '青松' }).waitFor({ timeout: T });
      await page.locator('.trace-list').getByText(/原文直判/).first().waitFor();
      await page.locator('.trace-list').getByText(/标签 · 产品/).first().waitFor();
      extra.push('structured_filter_scope', 'adaptive_grade_with_citations');
      // A new question with no matching evidence exercises the bounded retry loop.
      await page.getByRole('button', { name: '发送 ↗', exact: true }).waitFor();
      await page.getByRole('button', { name: '新对话', exact: true }).click();
      await page.locator('.chat-panel textarea').fill('木星大气的甲烷含量是多少？');
      await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
      const stats = page.locator('.chat-inspector .retrieval-summary dd');
      await page.locator('.message.assistant .answer-text').filter({ hasText: '暂无足够依据' }).waitFor({ timeout: T });
      assert.deepEqual(await stats.allTextContents(), ['4 轮', '1 次', '3 次']);
      await page.locator('.chat-inspector .retrieval-summary').screenshot({
        path: path.join(output, 'ui_retrieval_reuse.png')
      });
      await page.getByRole('button', { name: '查看完整记录', exact: true }).click();
      await page.locator('.el-drawer .retrieval-summary').waitFor();
      assert.deepEqual(await page.locator('.el-drawer .retrieval-summary dd').allTextContents(), ['4 轮', '1 次', '3 次']);
      extra.push('retrieval_reuse_live_and_history');
      await page.keyboard.press('Escape');
      await page.getByRole('dialog', { name: '运行记录' }).waitFor({ state: 'hidden' });
      await page.setViewportSize({ width: 390, height: 844 });
      const openMenu = page.getByRole('button', { name: '打开导航' });
      await openMenu.click();
      assert.equal(await page.locator('nav button').count(), 9);
      await nav('文档与片段');
      await page.getByRole('button', { name: '重建索引' }).click({ trial: true });
      assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
      await openMenu.click();
      await page.keyboard.press('Escape');
      await openMenu.click();
      await nav('知识问答');
      await page.locator('.chat-panel textarea').fill('草稿不应跨登录保留');
      await openMenu.click();
      await Promise.all([page.waitForEvent('load'), page.getByRole('button', { name: '退出登录' }).click()]);
      await page.getByPlaceholder('至少 3 位字母、数字或下划线').fill(username);
      await page.getByPlaceholder('至少 8 位').fill('ui-test-password-123');
      await page.getByRole('button', { name: '登录', exact: true }).click();
      const composer = page.locator('.chat-panel textarea');
      await composer.waitFor();
      assert.equal(await composer.inputValue(), '');
      extra.push('mobile_navigation_and_document_actions', 'logout_discards_draft');
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.getByRole('button', { name: '＋ 创建知识库', exact: true }).click();
      await page.getByPlaceholder('知识库名称', { exact: true }).fill('项目协作手册');
      await page.getByRole('button', { name: '创建', exact: true }).click();
      await page.locator('.sidebar').getByText('项目协作手册', { exact: true }).waitFor();
      await nav('文档与片段');
      for (const file of ['星河分工.md', '青松小组.md']) {
        const [chooser] = await Promise.all([page.waitForEvent('filechooser'),
          page.getByRole('button', { name: '＋ 上传文档', exact: true }).click()]);
        await chooser.setFiles(path.resolve(__dirname, '../examples/', file));
        await page.locator('.document-row').filter({ hasText: file }).getByText('ready', { exact: true }).waitFor({ timeout: T });
      }
      await nav('检索策略');
      for (const title of ['多智能体协作', '关系图检索']) {
        await page.locator('.switch-item').filter({ hasText: title }).locator('.el-switch').click();
      }
      const saved = page.waitForResponse(r => r.url().endsWith('/config') && r.request().method() === 'PUT');
      await page.getByRole('button', { name: '保存策略' }).click();
      assert.equal((await saved).status(), 200);
      await nav('知识问答');
      const shelf = page.getByRole('button', { name: '主题记忆', exact: true });
      await shelf.click();
      await page.getByPlaceholder('例如，主线').fill('主线');
      await page.getByPlaceholder('例如，星河项目').fill('星河项目');
      await page.getByRole('button', { name: '保存主题' }).click();
      await page.getByRole('button', { name: '插入主题 主线' }).waitFor({ timeout: T });
      await page.reload();
      await shelf.click();
      await page.getByRole('button', { name: '插入主题 主线' }).click();
      assert.equal(await composer.inputValue(), '@{主线}');
      await composer.fill('@{主线}的负责团队是谁？该团队的负责人是谁？');
      await page.getByRole('button', { name: '发送 ↗', exact: true }).click();
      const pathCard = page.locator('.chat-inspector .paths');
      await page.locator('.message.assistant .answer-text').filter({ hasText: '林岚' }).waitFor({ timeout: T });
      await page.getByRole('button', { name: '发送 ↗', exact: true }).waitFor();
      assert.deepEqual(await pathCard.locator('.node').allTextContents(), ['星河项目', '青松小组', '林岚']);
      await pathCard.locator('summary').last().click();
      await pathCard.getByText(/青松小组.md/).waitFor();
      await page.getByText('证据查证员', { exact: true }).first().waitFor();
      await page.screenshot({ path: path.join(output, 'ui_graph.png'), animations: 'disabled' });
      await page.setViewportSize({ width: 390, height: 844 });
      await shelf.click();
      await page.getByRole('button', { name: '插入主题 主线' }).waitFor();
      assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
      await page.screenshot({ path: path.join(output, 'ui_memory.png'), animations: 'disabled' });
      extra.push('memory_reload', 'two_hop_graph_sources', 'multi_agent_steps', 'mobile_memory');

    }
    assert.deepEqual(errors, []);
    const result = { passed: true, checks: ['registration', 'knowledge_base', 'sample_upload',
      'ready_status', 'chat_final_answer_and_citations', 'inline_reference_to_source', 'retrieval_debug', 'ten_switches', 'evaluation_chart',
      'supervisor_trace', 'review_after_refresh', 'feedback_regression', ...extra,
      'three_strategy_comparison', 'document_generated_dataset', 'application_creation_and_chat',
      'feedback_and_manual_dataset', 'model_connectivity_test', 'replacement_file_and_new_revision',
      'refresh_login_and_history', 'explicit_cancel_and_draft_cleanup', 'refresh_active_run_recovery', 'mocked_missing_judge_values_render', 'mocked_protocol_error_render'],
      page_errors: errors, screenshots: ['ui_documents.png', 'ui_chat.png', 'ui_trace.png', 'ui_review.png', 'ui_retrieval.png', 'ui_evaluation.png',
        ...(extra.includes('retrieval_reuse_live_and_history') ? ['ui_retrieval_reuse.png', 'ui_graph.png', 'ui_memory.png'] : []),
        'ui_comparison.png', 'ui_applications.png', 'ui_feedback.png', 'ui_replacement.png', 'ui_recovery.png', 'ui_missing_judge.png'], mocked_checks: ['mocked_missing_judge_values_render', 'mocked_protocol_error_render'] };
    fs.writeFileSync(path.resolve(path.join(output, 'ui_e2e.json')), JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await context.close(); await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
