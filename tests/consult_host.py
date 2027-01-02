"""Local-only UI fixture. Deny all outgoing Python socket connections."""
import json
import os
import sys
from unittest.mock import patch

from atlas import desktop, providers


def deny_connections(event,args):
    if event=="socket.connect":
        raise AssertionError("No outgoing connections in this test")


def answer(model,payload):
    if model==providers.CHAT:
        content=json.dumps(dict(choice=1,reason="<mark>untrusted reply</mark>"))
        return dict(choices=[dict(message=dict(content=content))])
    return dict(data=[dict(index=i,embedding=[1.0]+[0.]*(providers.DIM-1))
                      for i in range(len(payload["input"]))])


if __name__=="__main__":
    sys.addaudithook(deny_connections)
    with patch.object(providers,"post",side_effect=answer),patch.dict(os.environ,{
                "DEEPSEEK_API_KEY":"test-placeholder-only","DASHSCOPE_API_KEY":"test-placeholder-only"}):
        desktop.main()
