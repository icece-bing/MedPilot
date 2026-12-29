"""Run one command against a fresh local Neo4j test graph. No access to an existing data directory."""
import os
import sys
import time
import secrets
import tempfile
import shutil
import socket
import json
import subprocess
from pathlib import Path
from contextlib import contextmanager

import py2neo

DISEASES = "高血压 糖尿病 肺炎 冠心病 哮喘 胃炎 痛风 贫血 肺结核 偏头痛 甲亢 乙肝 鼻炎 肾结石 白内障 感冒 脑梗死 支气管炎 胆囊炎 胃溃疡 骨质疏松 心肌炎 尿路感染 肝硬化 过敏性鼻炎".split()
RELATIONS = {
    "symptom": ("疾病的症状", "疾病症状"), "check": ("疾病所需检查", "检查项目"),
    "cure_department": ("疾病所属科目", "科目"), "cure_way": ("治疗的方法", "治疗方法"),
    "do_eat": ("疾病宜吃食物", "食物"), "not_eat": ("疾病忌吃食物", "食物"),
    "acompany": ("疾病的并发疾病", "疾病"), "recommand_drug": ("疾病使用药品", "药品"),
}


def records():
    with open("data/medical.json", encoding="utf8") as f:
        return {d["name"]: d for d in map(json.loads, f) if d["name"] in DISEASES}


def populate(graph):
    docs = records()
    assert len(docs) == len(DISEASES)
    rows = [{"名称": name, "疾病简介": d.get("desc"), "预防措施": d.get("prevent"),
             "疾病病因": d.get("cause"), "治疗周期": d.get("cure_lasttime"),
             "治愈概率": d.get("cured_prob"), "疾病易感人群": d.get("easy_get")}
            for name, d in docs.items()]
    graph.run("UNWIND $rows AS row CREATE (d:疾病) SET d = row", rows=rows).data()
    for key, (relation, label) in RELATIONS.items():
        pairs = []
        for name, doc in docs.items():
            values = doc.get(key) or []
            if key == "cure_department":
                values = values[-1:]
            if key == "do_eat":
                values = values + doc.get("recommand_eat", [])
            for value in dict.fromkeys(values):
                pairs.append([name, value.removesuffix("...")])
        graph.run(f"UNWIND $pairs AS p MATCH (d:疾病 {{名称:p[0]}}) "
                  f"MERGE (t:{label} {{名称:p[1]}}) MERGE (d)-[:{relation}]->(t)", pairs=pairs).data()


@contextmanager
def isolated_graph():
    source = Path(os.environ.get("EVAL_NEO4J_HOME", "neo4j/neo4j-community-5.18.1")).resolve()
    jdk = Path(os.environ.get("EVAL_JAVA_HOME", "neo4j/jdk17/jdk-17.0.20.1+1")).resolve()
    java = str(jdk / "bin/java.exe")
    with tempfile.TemporaryDirectory(prefix="mpeval-", dir=".") as tmp:
        home = Path(tmp).resolve()
        conf = home / "conf"
        conf.mkdir()
        for name in ("server-logs.xml", "user-logs.xml"):
            shutil.copyfile(source / "conf" / name, conf / name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (conf / "neo4j.conf").write_text(
            f"server.http.enabled=true\nserver.http.listen_address=127.0.0.1:{port}\n"
            "server.bolt.enabled=false\nserver.https.enabled=false\nserver.memory.pagecache.size=64m\n",
            encoding="utf8")
        password = secrets.token_hex(20)
        url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, NEO4J_HOME=str(home), NEO4J_CONF=str(conf), JAVA_HOME=str(jdk))
        cmd = [java, "-Xmx384m", "--add-opens=java.base/java.nio=ALL-UNNAMED",
               "--add-opens=java.base/java.io=ALL-UNNAMED", "--add-opens=java.base/sun.nio.ch=ALL-UNNAMED",
               "-cp", str(source / "lib/*")]
        init = subprocess.run([*cmd, "org.neo4j.cli.AdminTool", "dbms", "set-initial-password", password],
                              env=env, cwd=home)
        if init.returncode:
            raise RuntimeError("Cannot initialize isolated test instance")
        process = subprocess.Popen([*cmd, "org.neo4j.server.CommunityEntryPoint", f"--home-dir={home}",
                                    f"--config-dir={conf}"], env=env, cwd=home)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Test graph startup failed")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(0.5)
            graph = py2neo.Graph(url, auth=("neo4j", password), name="neo4j")
            populate(graph)
            print("Isolated graph ready:", graph.run("MATCH ()-[r]->() RETURN count(r)").evaluate(), flush=True)
            yield dict(os.environ, NEO4J_URL=url, NEO4J_USER="neo4j", NEO4J_PASSWORD=password, NEO4J_DBNAME="neo4j", MEDPILOT_FIXTURE="medical.json-25")
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    with isolated_graph() as environment:
        if len(sys.argv) > 1:
            sys.exit(subprocess.call([sys.executable, "-B", "-m", *sys.argv[1:]], env=environment))

