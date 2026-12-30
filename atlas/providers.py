"""Small synchronous clients. Fixed destinations, no redirects, no raw response logging."""
import hashlib
import http.client
import json
import math
import os
import time
from contextlib import closing

CHAT = "deepseek-flash"
EMBED = "text-embedding-v4"
DIM = 1024
ENDPOINTS = {
    CHAT: ("api.deepseek.com", "/chat/completions", "DEEPSEEK_API_KEY"),
    EMBED: ("dashscope.aliyuncs.com", "/compatible-mode/v1/embeddings", "DASHSCOPE_API_KEY"),
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


class Unavailable(Exception):
    pass


def post(model, payload):
    host, path, variable = ENDPOINTS[model]
    secret = os.getenv(variable, "").strip()
    if not secret:
        raise Unavailable("missing_key")
    with closing(http.client.HTTPSConnection(host, timeout=35)) as client:
        client.request("POST", path, encode(payload),
                       {"Content-Type": "application/json", "Authorization": "Bearer " + secret})
        response = client.getresponse()
        if response.status != 200:
            raise Unavailable(f"http_{response.status}")
        return json.loads(response.read(1_000_000))


def decode_vectors(rows, count):
    vectors = {}
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError
    for row in rows:
        i, vector = row["index"], row["embedding"]
        if (type(i) is not int or i not in range(count) or i in vectors or
                not isinstance(vector, list) or len(vector) != DIM or not any(vector) or
                not all(type(v) in (float, int) and math.isfinite(v) and abs(v) < 1e8 for v in vector)):
            raise ValueError
        vectors[i] = vector
    return [vectors[i] for i in range(count)]


class Session:
    def __init__(self, index, allowance=None):
        self.index = index
        self.allowance = allowance
        self.records = []
        index.db.execute("""CREATE TABLE IF NOT EXISTS inference (
            digest TEXT PRIMARY KEY, value TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
        index.db.execute("CREATE TABLE IF NOT EXISTS vectors(digest TEXT PRIMARY KEY, vector TEXT)")

    def request(self, stage, payload, check):
        model = payload["model"]
        key = hashlib.sha256(encode([self.index.stats["snapshot"], ENDPOINTS[model][:2], payload])).hexdigest()
        record = dict(stage=stage, model=model, digest=key, state="offline")
        self.records.append(record)
        start = time.perf_counter_ns()
        try:
            row = self.index.db.execute("SELECT value FROM inference WHERE digest=?", (key,)).fetchone()
            if row:
                record["state"] = "cache"
                return check(json.loads(row[0]))
            if not getattr(self.index, "online", False):
                return None
            if self.allowance is not None:
                if hasattr(self.allowance,"reserve"):
                    if not self.allowance.reserve():
                        raise Unavailable("budget")
                elif self.allowance[0]>0:
                    self.allowance[0] -= 1
                else:
                    raise Unavailable("budget")
            response = post(model, payload)
            reported = response.get("model", "")
            if isinstance(reported, str) and reported.startswith(model):
                record["reported"] = reported[:70]
            record["tokens"] = {k: v for k, v in response.get("usage", {}).items()
                                if k in ("prompt_tokens", "completion_tokens", "total_tokens") and type(v) is int}
            if model == CHAT:
                value = json.loads(response["choices"][0]["message"]["content"])
            else:
                value = response["data"]
            result = check(value)
            with self.index.db:
                self.index.db.execute("INSERT OR REPLACE INTO inference(digest,value) VALUES(?,?)",
                                      (key, encode(value).decode()))
            record["state"] = "live"
            return result
        except Unavailable as exc:
            record["state"] = str(exc)
        except (OSError, http.client.HTTPException):
            record["state"] = "network"
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError):
            record["state"] = "invalid"
        finally:
            record["elapsed_ns"] = time.perf_counter_ns() - start

    def chat(self, stage, prompt, data, check):
        messages = [dict(role="system", content=prompt), dict(role="user", content=encode(data).decode())]
        return self.request(stage, dict(model=CHAT, messages=messages, temperature=0,
                            max_tokens=1600, response_format={"type":"json_object"},
                            thinking={"type":"disabled"}), check)

    def embed(self, stage, texts):
        if stage != "documents":
            return self.batch(stage,texts)
        start = time.perf_counter_ns()
        keys = [hashlib.sha256(encode([ENDPOINTS[EMBED][:2],EMBED,DIM,t])).hexdigest() for t in texts]
        found = {}
        db = self.index.db
        for key in set(keys):
            row = db.execute("SELECT vector FROM vectors WHERE digest=?",(key,)).fetchone()
            if row:
                found[key] = decode_vectors([dict(index=0,embedding=json.loads(row[0]))],1)[0]
        missing = {k:t for k,t in zip(keys,texts) if k not in found}
        if missing:
            result = self.batch(stage,list(missing.values()))
            self.records[-1].update(reused=len(texts)-len(missing),requested=len(missing))
            if not result:
                return None
            with db:
                for key,vector in zip(missing,result):
                    db.execute("INSERT OR REPLACE INTO vectors VALUES(?,?)",(key,encode(vector).decode()))
                    found[key] = vector
        else:
            self.records.append(dict(stage=stage,model=EMBED,state="cache",requested=0,reused=len(texts),
                                     digest=hashlib.sha256(encode(keys)).hexdigest(),
                                     elapsed_ns=time.perf_counter_ns()-start))
        return [found[key] for key in keys]

    def batch(self,stage,texts):
        return self.request(stage, dict(model=EMBED, input=texts, dimensions=DIM, encoding_format="float"),
                            lambda rows: decode_vectors(rows, len(texts)))
