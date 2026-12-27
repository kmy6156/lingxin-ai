from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import shutil  # 逐行注释：导入当前文件需要的模块。
from dataclasses import dataclass  # 逐行注释：从 dataclasses 导入当前文件需要的对象。
from datetime import datetime  # 逐行注释：从 datetime 导入当前文件需要的对象。
from pathlib import Path  # 逐行注释：从 pathlib 导入当前文件需要的对象。

import httpx  # 逐行注释：导入当前文件需要的模块。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.models.entities import KnowledgeChunk  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。


PRIMARY_RETRIEVAL_LABEL = "Chroma vector + BM25 hybrid + local reranker"  # 逐行注释：设置或更新 PRIMARY_RETRIEVAL_LABEL 的值。
FALLBACK_RETRIEVAL_LABEL = "local BM25 + hybrid_score reranker"  # 逐行注释：设置或更新 FALLBACK_RETRIEVAL_LABEL 的值。


class VectorStoreUnavailable(RuntimeError):  # 逐行注释：定义 VectorStoreUnavailable 类。
    pass  # 逐行注释：占位语句，不执行实际操作。


@dataclass  # 逐行注释：为下面的定义应用装饰器。
class VectorSearchHit:  # 逐行注释：定义 VectorSearchHit 类。
    chunk_id: int | None  # 逐行注释：执行当前业务语句。
    source: str  # 逐行注释：执行当前业务语句。
    source_index: int  # 逐行注释：执行当前业务语句。
    content: str  # 逐行注释：执行当前业务语句。
    score: float  # 逐行注释：执行当前业务语句。


class ChromaKnowledgeStore:  # 逐行注释：定义 ChromaKnowledgeStore 类。
    """Primary RAG path: OpenAI text-embedding-3-small embeddings stored and queried in Chroma."""  # 逐行注释：执行当前业务语句。

    def __init__(self, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。
        self.can_embed = False  # 逐行注释：设置或更新 can_embed 的值。
        self.error = ""  # 逐行注释：设置或更新 error 的值。
        # 向量检索是增强能力，不是聊天必需能力；默认不可用时记录原因并允许降级。
        if not settings.knowledge_vector_enabled:  # 逐行注释：满足条件时进入该分支。
            self.error = "Chroma 向量库未启用"  # 逐行注释：设置或更新 error 的值。
            return  # 逐行注释：结束当前函数并返回空值。
        if not settings.openai_api_key:  # 逐行注释：满足条件时进入该分支。
            if settings.knowledge_vector_required:  # 逐行注释：满足条件时进入该分支。
                raise VectorStoreUnavailable("缺少 OPENAI_API_KEY，无法启用 Chroma + text-embedding-3-small 主检索方案")  # 逐行注释：抛出异常并中断当前流程。
            self.error = f"缺少 OPENAI_API_KEY，Chroma + text-embedding-3-small 不可用，已回退到{FALLBACK_RETRIEVAL_LABEL}"  # 逐行注释：设置或更新 error 的值。
            return  # 逐行注释：结束当前函数并返回空值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            import chromadb  # 逐行注释：导入当前文件需要的模块。
        except ImportError as exc:  # 逐行注释：处理指定异常情况。
            if settings.knowledge_vector_required:  # 逐行注释：满足条件时进入该分支。
                raise VectorStoreUnavailable("缺少 chromadb 依赖，无法启用 Chroma + text-embedding-3-small 主检索方案") from exc  # 逐行注释：抛出异常并中断当前流程。
            self.error = f"缺少 chromadb 依赖，Chroma + text-embedding-3-small 不可用，已回退到{FALLBACK_RETRIEVAL_LABEL}"  # 逐行注释：设置或更新 error 的值。
            return  # 逐行注释：结束当前函数并返回空值。

        persist_dir = self._resolve_path(settings.chroma_persist_dir)  # 逐行注释：设置或更新 persist_dir 的值。
        persist_dir.mkdir(parents=True, exist_ok=True)  # 逐行注释：设置或更新 persist_dir.mkdir(parents 的值。
        # 使用持久化 Chroma，重启后无需重新向量化全部知识库。
        self.persist_dir = persist_dir  # 逐行注释：设置或更新 persist_dir 的值。
        self.client = chromadb.PersistentClient(path=str(persist_dir))  # 逐行注释：设置或更新 client 的值。
        self.collection = self.client.get_or_create_collection(  # 逐行注释：设置或更新 collection 的值。
            name=settings.chroma_collection_name,  # 逐行注释：设置或更新 name 的值。
            embedding_function=None,  # 逐行注释：设置或更新 embedding_function 的值。
            metadata={"hnsw:space": "cosine", "embedding_model": settings.openai_embedding_model},  # 逐行注释：设置或更新 metadata 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.can_embed = settings.knowledge_vector_enabled  # 逐行注释：设置或更新 can_embed 的值。

    def upsert_chunks(self, chunks: list[KnowledgeChunk], embeddings: list[list[float]]) -> int:  # 逐行注释：定义函数 upsert_chunks。
        # Chroma 的 id 与数据库 chunk id 建立稳定映射，便于查询后回查 ORM 记录。
        rows = [chunk for chunk in chunks if chunk.id is not None and chunk.content.strip()]  # 逐行注释：设置或更新 rows 的值。
        if not rows:  # 逐行注释：满足条件时进入该分支。
            return 0  # 逐行注释：返回当前计算结果。
        ids = [self._id(chunk.id) for chunk in rows]  # 逐行注释：设置或更新 ids 的值。
        documents = [chunk.content for chunk in rows]  # 逐行注释：设置或更新 documents 的值。
        metadatas = [  # 逐行注释：设置或更新 metadatas 的值。
            {"db_id": int(chunk.id), "source": chunk.source, "source_index": int(chunk.source_index)}  # 逐行注释：调用 int 完成当前操作。
            for chunk in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。
        self.collection.upsert(ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings)  # 逐行注释：设置或更新 collection.upsert(ids 的值。
        self.snapshot()  # 逐行注释：调用当前对象的方法完成处理。
        return len(rows)  # 逐行注释：返回当前计算结果。

    def sync_chunks(self, chunks: list[KnowledgeChunk], embeddings: list[list[float]]) -> int:  # 逐行注释：定义函数 sync_chunks。
        # 全量同步时先删除 Chroma 中已经不在数据库里的陈旧切块。
        valid_ids = {self._id(int(chunk.id)) for chunk in chunks if chunk.id is not None}  # 逐行注释：设置或更新 valid_ids 的值。
        current_ids = set(self.collection.get().get("ids", []))  # 逐行注释：设置或更新 current_ids 的值。
        stale_ids = sorted(current_ids - valid_ids)  # 逐行注释：设置或更新 stale_ids 的值。
        if stale_ids:  # 逐行注释：满足条件时进入该分支。
            self.collection.delete(ids=stale_ids)  # 逐行注释：设置或更新 collection.delete(ids 的值。
        return self.upsert_chunks(chunks, embeddings)  # 逐行注释：返回当前计算结果。

    def has_exact_chunk_ids(self, chunks: list[KnowledgeChunk]) -> bool:  # 逐行注释：定义函数 has_exact_chunk_ids。
        valid_ids = {self._id(int(chunk.id)) for chunk in chunks if chunk.id is not None}  # 逐行注释：设置或更新 valid_ids 的值。
        current_ids = set(self.collection.get().get("ids", []))  # 逐行注释：设置或更新 current_ids 的值。
        return current_ids == valid_ids  # 逐行注释：返回当前计算结果。

    def delete_source(self, source: str) -> None:  # 逐行注释：定义函数 delete_source。
        if not self.can_embed:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        self.collection.delete(where={"source": source})  # 逐行注释：设置或更新 collection.delete(where 的值。

    def query(self, query_embedding: list[float], top_k: int) -> list[VectorSearchHit]:  # 逐行注释：定义函数 query。
        # Chroma 返回 cosine distance，这里转成越大越好的相似度分数。
        result = self.collection.query(  # 逐行注释：设置或更新 result 的值。
            query_embeddings=[query_embedding],  # 逐行注释：设置或更新 query_embeddings 的值。
            n_results=top_k,  # 逐行注释：设置或更新 n_results 的值。
            include=["documents", "metadatas", "distances"],  # 逐行注释：设置或更新 include 的值。
        )  # 逐行注释：结束当前多行表达式。
        documents = (result.get("documents") or [[]])[0]  # 逐行注释：设置或更新 documents 的值。
        metadatas = (result.get("metadatas") or [[]])[0]  # 逐行注释：设置或更新 metadatas 的值。
        distances = (result.get("distances") or [[]])[0]  # 逐行注释：设置或更新 distances 的值。
        hits = []  # 逐行注释：设置或更新 hits 的值。
        for index, document in enumerate(documents):  # 逐行注释：遍历集合并逐项处理。
            metadata = metadatas[index] if index < len(metadatas) else {}  # 逐行注释：设置或更新 metadata 的值。
            distance = float(distances[index]) if index < len(distances) else 1.0  # 逐行注释：设置或更新 distance 的值。
            hits.append(  # 逐行注释：开始构造当前多行表达式。
                VectorSearchHit(  # 逐行注释：开始构造当前多行表达式。
                    chunk_id=int(metadata["db_id"]) if metadata.get("db_id") is not None else None,  # 逐行注释：设置或更新 chunk_id 的值。
                    source=str(metadata.get("source", "")),  # 逐行注释：设置或更新 source 的值。
                    source_index=int(metadata.get("source_index", 0)),  # 逐行注释：设置或更新 source_index 的值。
                    content=document or "",  # 逐行注释：设置或更新 content 的值。
                    score=1.0 / (1.0 + max(0.0, distance)),  # 逐行注释：设置或更新 score 的值。
                )  # 逐行注释：结束当前多行表达式。
            )  # 逐行注释：结束当前多行表达式。
        return hits  # 逐行注释：返回当前计算结果。

    def embed_texts(self, texts: list[str]) -> list[list[float]]:  # 逐行注释：定义函数 embed_texts。
        # 所有 embedding 请求集中经过这里，便于统一处理向量服务不可用的错误。
        if not self.can_embed:  # 逐行注释：满足条件时进入该分支。
            raise VectorStoreUnavailable(self.error or "Chroma + text-embedding-3-small 主检索方案不可用")  # 逐行注释：抛出异常并中断当前流程。
        return self._embed(texts)  # 逐行注释：返回当前计算结果。

    def snapshot(self) -> str | None:  # 逐行注释：定义函数 snapshot。
        # 每次 upsert 后保留一个 Chroma 目录快照，便于人工排查或回滚。
        if not self.can_embed:  # 逐行注释：满足条件时进入该分支。
            return None  # 逐行注释：返回当前计算结果。
        if not self.persist_dir.exists():  # 逐行注释：满足条件时进入该分支。
            return None  # 逐行注释：返回当前计算结果。
        snapshot_root = self._resolve_path(self.settings.chroma_snapshot_dir)  # 逐行注释：设置或更新 snapshot_root 的值。
        snapshot_root.mkdir(parents=True, exist_ok=True)  # 逐行注释：设置或更新 snapshot_root.mkdir(parents 的值。
        destination = snapshot_root / datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")  # 逐行注释：设置或更新 destination 的值。
        shutil.copytree(self.persist_dir, destination)  # 逐行注释：调用 copytree 完成当前操作。
        self._prune_snapshots(snapshot_root)  # 逐行注释：调用当前对象的方法完成处理。
        return str(destination)  # 逐行注释：返回当前计算结果。

    def count(self) -> int:  # 逐行注释：定义函数 count。
        if not self.can_embed:  # 逐行注释：满足条件时进入该分支。
            return 0  # 逐行注释：返回当前计算结果。
        return int(self.collection.count())  # 逐行注释：返回当前计算结果。

    def _embed(self, texts: list[str]) -> list[list[float]]:  # 逐行注释：定义函数 _embed。
        # 直接调用 OpenAI-compatible embeddings API，不依赖 LangChain 包装。
        payload = {  # 逐行注释：设置或更新 payload 的值。
            "model": self.settings.openai_embedding_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "input": [text if text.strip() else " " for text in texts],  # 逐行注释：调用 strip 完成当前操作。
        }  # 逐行注释：结束当前多行表达式。
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}  # 逐行注释：设置或更新 headers 的值。
        response = httpx.post(  # 逐行注释：设置或更新 response 的值。
            f"{self.settings.openai_base_url}/embeddings",  # 逐行注释：提供当前集合或参数中的一个元素。
            headers=headers,  # 逐行注释：设置或更新 headers 的值。
            json=payload,  # 逐行注释：设置或更新 json 的值。
            timeout=self.settings.embedding_timeout_seconds,  # 逐行注释：设置或更新 timeout 的值。
        )  # 逐行注释：结束当前多行表达式。
        response.raise_for_status()  # 逐行注释：调用 raise_for_status 完成当前操作。
        rows = sorted(response.json().get("data", []), key=lambda item: item.get("index", 0))  # 逐行注释：设置或更新 rows 的值。
        embeddings = [row.get("embedding") for row in rows]  # 逐行注释：设置或更新 embeddings 的值。
        if len(embeddings) != len(texts) or any(not embedding for embedding in embeddings):  # 逐行注释：满足条件时进入该分支。
            raise VectorStoreUnavailable("OpenAI embeddings 接口返回向量数量不匹配")  # 逐行注释：抛出异常并中断当前流程。
        return [[float(value) for value in embedding] for embedding in embeddings]  # 逐行注释：返回当前计算结果。

    def _resolve_path(self, value: str) -> Path:  # 逐行注释：定义函数 _resolve_path。
        # 配置可写相对路径，统一解析到项目根目录下。
        path = Path(value)  # 逐行注释：设置或更新 path 的值。
        return path if path.is_absolute() else self.settings.project_root / path  # 逐行注释：返回当前计算结果。

    def _prune_snapshots(self, snapshot_root: Path) -> None:  # 逐行注释：定义函数 _prune_snapshots。
        # 只保留最近若干个快照，避免本地磁盘无限增长。
        keep = max(1, self.settings.chroma_snapshot_keep)  # 逐行注释：设置或更新 keep 的值。
        snapshots = sorted([path for path in snapshot_root.iterdir() if path.is_dir()], reverse=True)  # 逐行注释：设置或更新 snapshots 的值。
        for stale in snapshots[keep:]:  # 逐行注释：遍历集合并逐项处理。
            shutil.rmtree(stale, ignore_errors=True)  # 逐行注释：设置或更新 shutil.rmtree(stale, ignore_errors 的值。

    def _id(self, chunk_id: int) -> str:  # 逐行注释：定义函数 _id。
        return f"knowledge-chunk-{chunk_id}"  # 逐行注释：返回当前计算结果。


ChromaKnowledgeVectorStore = ChromaKnowledgeStore  # 逐行注释：设置或更新 ChromaKnowledgeVectorStore 的值。
