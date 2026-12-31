# 参与维护

使用 Python 3.11 或更高版本和 Node.js 20 或更高版本。测试使用合成文档和模拟 USB，不需要连接硬件，也不会实际出纸。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
ruff check src tests
ruff format --check src tests
PYTHONPATH=src python -m unittest discover -s tests -v
node --input-type=module --check < src/dongting/static/main.js
node --test tests/pdf.test.mjs tests/plan.test.mjs
docker compose --env-file .env.example config -q
```

批量打印测试覆盖 1 至 5 个文档、逐文档页码、跨文档合版、第 6 个文档拒绝、回执丢失不重放和旧单文档接口兼容。打印回执丢失用例会模拟 TimeoutError，预期结果为拒绝重复提交。修改 USB 实现时，请在合并请求中注明测试设备、固件差异和实机验证范围。修改界面时请检查窄屏、触控和键盘操作；涉及微信入口时，用 `MicroMessenger` UA 确认入口显示，并注意网页不能读取聊天记录，只能调起微信文件选择器。

请从 main 创建主题分支。提交前检查暂存区，避免附带真实地址、口令、扫描件、打印文件或带有个人信息的截图。请使用合成样本复现问题。
