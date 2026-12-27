from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".ai/tools"))
import forge_sessions as sessions
import forge_runtime as runtime
from forge_core import ForgeError

AGENT = r'''
import json, sys, uuid
scenario = sys.argv[1]
session = uuid.uuid4().hex
def send(**kw):
    print(json.dumps({"jsonrpc":"2.0", **kw}), flush=True)

for line in sys.stdin:
    obj = json.loads(line)
    method, params = obj["method"], obj["params"]
    if method == "initialize":
        result = {"protocolVersion":1}
    elif method == "session/new":
        result = {"sessionId":session, "configOptions":[{"category":"model","id":"model","currentValue":"old"}]}
    elif method == "session/set_config_option":
        assert params["configId"] == "model" and params["value"] == "expected"
        result = {"configOptions":[{"category":"model","id":"model","currentValue":"expected"}]}
    elif method == "session/prompt":
        if scenario == "limit":
            send(id=obj["id"], error={"code":-32000,"message":"quota_exceeded"})
            break
        if scenario == "permission":
            send(id=53,method="session/request_permission",params={})
            sys.stdin.readline()
            break
        request = json.loads(params["prompt"][0]["text"].split("Required response: ")[-1])["request"]
        answer = json.dumps({"outcome":"CLEAN","request":request,"summary":"OK"})
        for value in (answer[:10], answer[10:]):
            send(method="session/update",params={"sessionId":"wrong" if scenario=="stale" else session,
                 "update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":value}}})
        result = {"stopReason":"end_turn"}
    else:
        sys.exit(7)
    send(id=obj["id"], result=result)
if scenario == "ok":
    from pathlib import Path
    Path("closed").write_text("EOF")
'''


class AcpTests(unittest.TestCase):
    def invoke(self, scenario):
        with tempfile.TemporaryDirectory() as name:
            file = Path(name) / "agent.py"
            file.write_text(AGENT, encoding="utf-8")
            with patch.object(runtime, "executable", return_value=[sys.executable, str(file), scenario]):
                report = sessions.invoke(Path(name), "opencode", {"model": "expected", "transport": "acp"},
                                         "reviewer", "Read only", {}, ["CLEAN"], 10, lambda: False)
                self.assertEqual((Path(name) / "closed").read_text(), "EOF")
                return report

    def test_select_model_and_assemble_one_turn(self):
        self.assertEqual(self.invoke("ok")["outcome"], "CLEAN")

    def test_fail_closed(self):
        with self.assertRaises(sessions.ProviderLimit):
            self.invoke("limit")
        with self.assertRaisesRegex(ForgeError, "permission"):
            self.invoke("permission")
        with self.assertRaisesRegex(ForgeError, "Unexpected ACP session"):
            self.invoke("stale")
