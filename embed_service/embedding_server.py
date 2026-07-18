"""独立嵌入 + 记忆服务 —— 运行在独立 venv 中，完全隔离 PyQt5 DLL 冲突。

启动: python embedding_server.py
端口: 127.0.0.1:5001
"""

import sys
import os
import threading
import warnings

# HuggingFace 国内镜像（必须在导入 sentence_transformers 之前设置）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from flask import Flask, request, jsonify

warnings.filterwarnings("ignore")

app = Flask(__name__)
_model = None
_model_lock = threading.Lock()

# chromadb 存储
_client = None
_collection = None
_db_lock = threading.Lock()

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pet_memory_db")
os.makedirs(DB_PATH, exist_ok=True)

# ── 模型 ──────────────────────────────────────────────

def get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model


# ── chromadb ──────────────────────────────────────────

def get_collection():
    global _client, _collection
    if _collection is None:
        with _db_lock:
            if _collection is None:
                import chromadb
                _client = chromadb.PersistentClient(path=DB_PATH)
                _collection = _client.get_or_create_collection(
                    name="pet_long_memory_v4",
                    metadata={"hnsw:space": "cosine"},
                )
    return _collection


# ── 路由 ──────────────────────────────────────────────

@app.route("/health", methods=["GET"])
def health():
    try:
        get_model()
        get_collection()
        return jsonify({"status": "ok"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/embed", methods=["POST"])
def embed():
    data = request.get_json(silent=True)
    if not data or "text" not in data:
        return jsonify({"error": "missing 'text' field"}), 400
    text = data["text"].strip()
    if not text:
        return jsonify({"embedding": []})
    try:
        model = get_model()
        vec = model.encode(text, show_progress_bar=False)
        return jsonify({"embedding": vec.tolist()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/memory/add", methods=["POST"])
def memory_add():
    """添加记忆：POST {"text": "..."}"""
    data = request.get_json(silent=True)
    if not data or "text" not in data:
        return jsonify({"error": "missing 'text' field"}), 400
    text = data["text"].strip()
    if not text:
        return jsonify({"error": "empty text"}), 400
    try:
        model = get_model()
        vec = model.encode(text, show_progress_bar=False).tolist()
        col = get_collection()
        import uuid, time
        doc_id = f"mem_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        col.add(
            embeddings=[vec],
            documents=[text],
            ids=[doc_id],
            metadatas=[{"ts": time.time()}],
        )
        return jsonify({"id": doc_id}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/memory/query", methods=["POST"])
def memory_query():
    """查询记忆：POST {"text": "...", "top_k": 3}"""
    data = request.get_json(silent=True)
    if not data or "text" not in data:
        return jsonify({"error": "missing 'text' field"}), 400
    text = data["text"].strip()
    top_k = data.get("top_k", 3)
    if not text:
        return jsonify({"memories": []})
    try:
        model = get_model()
        vec = model.encode(text, show_progress_bar=False).tolist()
        col = get_collection()
        results = col.query(
            query_embeddings=[vec],
            n_results=top_k,
            include=["documents"],
        )
        docs = results.get("documents", [[]])[0]
        return jsonify({"memories": [d[:200] for d in docs if d]}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/memory/count", methods=["GET"])
def memory_count():
    try:
        col = get_collection()
        return jsonify({"count": col.count()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print("[embed] loading all-MiniLM-L6-v2 + chromadb ...", flush=True)
    get_model()
    get_collection()
    print("[embed] ready on 127.0.0.1:5001", flush=True)
    app.run(host="127.0.0.1", port=5001, debug=False)
