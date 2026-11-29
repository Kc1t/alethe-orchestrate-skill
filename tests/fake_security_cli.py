"""Local structured-output fixture; never invokes an agent CLI."""
import json
import os
import sys

provider = sys.argv[1]
args = sys.argv[2:]
if "--help" in args:
    print("--disable --disallowedTools --strict-mcp-config --max-budget-usd "
          "--permission-prompts --setting-sources --disable-slash-commands --add-dir --tools")
elif provider == "opencode":
    config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}"))
    step = {"type": "step_finish", "sessionID": "ses_fake", "part": {"type": "step-finish", "cost": 0.01,
            "tokens": {"input": 100, "output": 20, "reasoning": 5, "cache": {"read": 400, "write": 0}}}}
    print(json.dumps({"type": "tool_use", "sessionID": "ses_fake", "part": {"type": "tool", "tool": "shell", "state": {
        "status": "error", "input": {"command": "sudo -n true"}, "error": "Permission denied: shell"}}}))
    print(json.dumps(step))
    print(json.dumps({"type": "text", "sessionID": "ses_fake", "part": {"type": "text", "text": json.dumps(config.get("permission"))}}))
    print(json.dumps(step))
elif provider == "copilot":
    start = {"toolCallId": "c1", "toolName": "bash", "arguments": {"command": "sudo -n true"}}
    print(json.dumps({"type": "tool.execution_start", "data": start}))
    print(json.dumps({"type": "tool.execution_complete", "data": {"toolCallId": "c1", "success": False,
                      "error": {"message": "Permission to run this tool was denied", "code": "denied"}}}))
    print(json.dumps({"type": "assistant.message", "data": {"content": " ".join(args)}}))
    print(json.dumps({"type": "result", "sessionId": "ses_copilot", "exitCode": 0,
                      "usage": {"premiumRequests": 1, "totalApiDurationMs": 10, "codeChanges": {}}}))
elif args == ["features", "list"]:
    print("multi_agent stable true\nmulti_agent_v2 stable false")
else:
    task = sys.stdin.read() if provider == "claude" else " ".join(args)
    denied = "emit-denied" in task
    error = "emit-error" in task
    print(json.dumps({"type": "result", "subtype": "error_during_execution" if error else "success",
                      "is_error": error, "result": "" if denied else "Finished fixture.",
                      "denied_actions": [{"action": "run_command"}] if denied else []}))
    if provider == "claude":
        print(json.dumps({"type": "system", "subtype": "task_summary"}))
