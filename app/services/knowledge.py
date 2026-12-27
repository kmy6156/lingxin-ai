from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
import logging  # 逐行注释：导入当前文件需要的模块。
import math  # 逐行注释：导入当前文件需要的模块。
import re  # 逐行注释：导入当前文件需要的模块。
from dataclasses import dataclass  # 逐行注释：从 dataclasses 导入当前文件需要的对象。
from typing import Hashable  # 逐行注释：从 typing 导入当前文件需要的对象。

from pypdf import PdfReader  # 逐行注释：从 pypdf 导入当前文件需要的对象。
from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.models.entities import KnowledgeChunk  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.services.vector_store import FALLBACK_RETRIEVAL_LABEL, PRIMARY_RETRIEVAL_LABEL, ChromaKnowledgeStore  # 逐行注释：从 app.services.vector_store 导入当前文件需要的对象。


logger = logging.getLogger(__name__)  # 逐行注释：设置或更新 logger 的值。


@dataclass  # 逐行注释：为下面的定义应用装饰器。
class SearchResult:  # 逐行注释：定义 SearchResult 类。
    # 统一表示一次检索命中的知识切块；score 越高越靠前。
    chunk_id: int | None  # 逐行注释：执行当前业务语句。
    source: str  # 逐行注释：执行当前业务语句。
    content: str  # 逐行注释：执行当前业务语句。
    score: float  # 逐行注释：执行当前业务语句。


@dataclass  # 逐行注释：为下面的定义应用装饰器。
class RetrievalCandidate:  # 逐行注释：定义 RetrievalCandidate 类。
    # 同一切块可能同时来自向量召回和 BM25 召回，这里保存两路分数用于融合。
    result: SearchResult  # 逐行注释：执行当前业务语句。
    vector_score: float = 0.0  # 逐行注释：设置或更新 vector_score 的值。
    bm25_score: float = 0.0  # 逐行注释：设置或更新 bm25_score 的值。


class KnowledgeService:  # 逐行注释：定义 KnowledgeService 类。
    def __init__(self, db: Session, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。
        # Chroma 是主检索路径；不可用时 KnowledgeService 会回退到本地 BM25。
        self.vector_store = ChromaKnowledgeStore(settings)  # 逐行注释：设置或更新 vector_store 的值。

    def count(self) -> int:  # 逐行注释：定义函数 count。
        return self.db.query(KnowledgeChunk).count()  # 逐行注释：返回当前计算结果。

    def ensure_source(self, source: str, content: str) -> int:  # 逐行注释：定义函数 ensure_source。
        # 启动时同步内置知识库：内容未变化则不重复删除/写入/向量化。
        chunks = chunk_text(content, self.settings.knowledge_chunk_size, self.settings.knowledge_chunk_overlap)  # 逐行注释：设置或更新 chunks 的值。
        existing = [  # 逐行注释：设置或更新 existing 的值。
            chunk.content  # 逐行注释：执行当前业务语句。
            for chunk in self.db.query(KnowledgeChunk)  # 逐行注释：遍历集合并逐项处理。
            .filter(KnowledgeChunk.source == source)  # 逐行注释：调用 filter 完成当前操作。
            .order_by(KnowledgeChunk.source_index.asc())  # 逐行注释：调用 order_by 完成当前操作。
            .all()  # 逐行注释：调用 all 完成当前操作。
        ]  # 逐行注释：结束当前多行表达式。
        if existing == chunks:  # 逐行注释：满足条件时进入该分支。
            return len(existing)  # 逐行注释：返回当前计算结果。
        return self.ingest(source, content)  # 逐行注释：返回当前计算结果。

    def status(self) -> dict:  # 逐行注释：定义函数 status。
        # 管理后台使用该状态判断当前走向量检索还是本地降级检索。
        vector_chunks = None  # 逐行注释：设置或更新 vector_chunks 的值。
        vector_error = getattr(self.vector_store, "error", "")  # 逐行注释：设置或更新 vector_error 的值。
        if self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            try:  # 逐行注释：开始捕获可能出现的异常。
                vector_chunks = self.vector_store.count()  # 逐行注释：设置或更新 vector_chunks 的值。
            except Exception as exc:  # 逐行注释：处理指定异常情况。
                vector_error = f"{type(exc).__name__}: {exc}"  # 逐行注释：设置或更新 vector_error 的值。
        return {  # 逐行注释：返回当前计算结果。
            "retrievalOrder": [  # 逐行注释：开始构造当前多行表达式。
                PRIMARY_RETRIEVAL_LABEL,  # 逐行注释：提供当前集合或参数中的一个元素。
                f"{FALLBACK_RETRIEVAL_LABEL} when OPENAI_API_KEY/chromadb/vector call is unavailable",  # 逐行注释：提供当前集合或参数中的一个元素。
            ],  # 逐行注释：结束当前多行表达式。
            "primaryRetrieval": PRIMARY_RETRIEVAL_LABEL,  # 逐行注释：提供当前集合或参数中的一个元素。
            "fallbackRetrieval": FALLBACK_RETRIEVAL_LABEL,  # 逐行注释：提供当前集合或参数中的一个元素。
            "databaseChunks": self.count(),  # 逐行注释：调用 count 完成当前操作。
            "vectorEnabled": self.settings.knowledge_vector_enabled,  # 逐行注释：提供当前集合或参数中的一个元素。
            "vectorAvailable": self.vector_store.can_embed,  # 逐行注释：提供当前集合或参数中的一个元素。
            "vectorRequired": self.settings.knowledge_vector_required,  # 逐行注释：提供当前集合或参数中的一个元素。
            "embeddingModel": self.settings.openai_embedding_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "vectorChunks": vector_chunks,  # 逐行注释：提供当前集合或参数中的一个元素。
            "chromaPersistDir": self.settings.chroma_persist_dir,  # 逐行注释：提供当前集合或参数中的一个元素。
            "chromaCollectionName": self.settings.chroma_collection_name,  # 逐行注释：提供当前集合或参数中的一个元素。
            "chromaSnapshotDir": self.settings.chroma_snapshot_dir,  # 逐行注释：提供当前集合或参数中的一个元素。
            "candidateK": self.settings.knowledge_candidate_k,  # 逐行注释：提供当前集合或参数中的一个元素。
            "hybridVectorWeight": self.settings.knowledge_hybrid_vector_weight,  # 逐行注释：提供当前集合或参数中的一个元素。
            "hybridBm25Weight": self.settings.knowledge_hybrid_bm25_weight,  # 逐行注释：提供当前集合或参数中的一个元素。
            "rerankEnabled": self.settings.knowledge_rerank_enabled,  # 逐行注释：提供当前集合或参数中的一个元素。
            "vectorError": vector_error,  # 逐行注释：提供当前集合或参数中的一个元素。
        }  # 逐行注释：结束当前多行表达式。

    def rebuild_vector_index(self) -> int:  # 逐行注释：定义函数 rebuild_vector_index。
        # 手动重建 Chroma 索引，并把生成的 embedding_json 回写到数据库。
        if not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(getattr(self.vector_store, "error", "") or "Chroma 向量库不可用")  # 逐行注释：抛出异常并中断当前流程。
        rows = self.db.query(KnowledgeChunk).order_by(KnowledgeChunk.source.asc(), KnowledgeChunk.source_index.asc()).all()  # 逐行注释：设置或更新 rows 的值。
        self._sync_vector_chunks(rows)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return len(rows)  # 逐行注释：返回当前计算结果。

    def backup_vector_index(self) -> str:  # 逐行注释：定义函数 backup_vector_index。
        # 备份 Chroma 持久化目录，便于上线前后保留可回滚快照。
        if not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(getattr(self.vector_store, "error", "") or "Chroma 向量库不可用")  # 逐行注释：抛出异常并中断当前流程。
        snapshot = self.vector_store.snapshot()  # 逐行注释：设置或更新 snapshot 的值。
        if snapshot is None:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError("Chroma 持久化目录不存在，无法生成快照")  # 逐行注释：抛出异常并中断当前流程。
        return snapshot  # 逐行注释：返回当前计算结果。

    def ingest(self, source: str, content: str) -> int:  # 逐行注释：定义函数 ingest。
        # 入库采用“按来源整体替换”，保证同一个 source 的切块顺序和向量库一致。
        chunks = chunk_text(content, self.settings.knowledge_chunk_size, self.settings.knowledge_chunk_overlap)  # 逐行注释：设置或更新 chunks 的值。
        self._delete_vector_source(source)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.query(KnowledgeChunk).filter(KnowledgeChunk.source == source).delete()  # 逐行注释：调用当前对象的方法完成处理。
        rows = []  # 逐行注释：设置或更新 rows 的值。
        for index, chunk in enumerate(chunks):  # 逐行注释：遍历集合并逐项处理。
            row = KnowledgeChunk(source=source, source_index=index, content=chunk)  # 逐行注释：设置或更新 row 的值。
            self.db.add(row)  # 逐行注释：调用当前对象的方法完成处理。
            rows.append(row)  # 逐行注释：调用 append 完成当前操作。
        self.db.flush()  # 逐行注释：调用当前对象的方法完成处理。
        self._index_vector_chunks(rows)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return len(chunks)  # 逐行注释：返回当前计算结果。

    def ingest_file(self, filename: str, data: bytes) -> int:  # 逐行注释：定义函数 ingest_file。
        # PDF 使用 pypdf 抽取文本，其余文件按 UTF-8 文本处理并忽略非法字节。
        lower = filename.lower()  # 逐行注释：设置或更新 lower 的值。
        if lower.endswith(".pdf"):  # 逐行注释：满足条件时进入该分支。
            text = extract_pdf(data)  # 逐行注释：设置或更新 text 的值。
        else:  # 逐行注释：处理前面条件都不满足的情况。
            text = data.decode("utf-8", errors="ignore")  # 逐行注释：设置或更新 text 的值。
        return self.ingest(filename, text)  # 逐行注释：返回当前计算结果。

    def retrieve(self, query: str, top_k: int | None = None) -> list[SearchResult]:  # 逐行注释：定义函数 retrieve。
        # 检索主流程：向量召回 + BM25 召回 -> 分数归一化融合 -> 本地 rerank -> 邻近块扩展。
        top_k = top_k or self.settings.knowledge_top_k  # 逐行注释：设置或更新 top_k 的值。
        candidate_k = self._candidate_k(top_k)  # 逐行注释：设置或更新 candidate_k 的值。
        chunks = self.db.query(KnowledgeChunk).all()  # 逐行注释：设置或更新 chunks 的值。
        # Primary retrieval now uses hybrid recall: semantic vector candidates
        # plus BM25 keyword candidates, followed by deterministic local rerank.
        vector_results = self._retrieve_vector(query, candidate_k)  # 逐行注释：设置或更新 vector_results 的值。
        bm25_results = self._retrieve_bm25(query, candidate_k, chunks)  # 逐行注释：设置或更新 bm25_results 的值。
        ranked = self._fuse_and_rerank(query, vector_results, bm25_results, top_k)  # 逐行注释：设置或更新 ranked 的值。
        if ranked:  # 逐行注释：满足条件时进入该分支。
            return self._expand_best(ranked, top_k)  # 逐行注释：返回当前计算结果。
        return []  # 逐行注释：返回当前计算结果。

    def _retrieve_bm25(self, query: str, top_k: int, chunks: list[KnowledgeChunk] | None = None) -> list[SearchResult]:  # 逐行注释：定义函数 _retrieve_bm25。
        # 本地关键词召回，既作为混合检索的一路，也作为向量不可用时的兜底。
        chunks = chunks if chunks is not None else self.db.query(KnowledgeChunk).all()  # 逐行注释：设置或更新 chunks 的值。
        scores = bm25_scores(query, chunks)  # 逐行注释：设置或更新 scores 的值。
        ranked = [  # 逐行注释：设置或更新 ranked 的值。
            SearchResult(chunk.id, chunk.source, chunk.content, scores.get(chunk.id, 0.0))  # 逐行注释：调用 SearchResult 完成当前操作。
            for chunk in chunks  # 逐行注释：遍历集合并逐项处理。
            if chunk.id is not None and scores.get(chunk.id, 0.0) > 0  # 逐行注释：满足条件时进入该分支。
        ]  # 逐行注释：结束当前多行表达式。
        ranked.sort(key=lambda item: item.score, reverse=True)  # 逐行注释：设置或更新 ranked.sort(key 的值。
        return ranked[:top_k]  # 逐行注释：返回当前计算结果。

    def _fuse_and_rerank(  # 逐行注释：定义函数 _fuse_and_rerank。
        self,  # 逐行注释：提供当前集合或参数中的一个元素。
        query: str,  # 逐行注释：提供当前集合或参数中的一个元素。
        vector_results: list[SearchResult],  # 逐行注释：提供当前集合或参数中的一个元素。
        bm25_results: list[SearchResult],  # 逐行注释：提供当前集合或参数中的一个元素。
        top_k: int,  # 逐行注释：提供当前集合或参数中的一个元素。
    ) -> list[SearchResult]:  # 逐行注释：开始一个新的代码块。
        candidates: dict[Hashable, RetrievalCandidate] = {}  # 逐行注释：设置或更新 candidates 的值。
        vector_scores = {result_key(item): item.score for item in vector_results if item.score > 0}  # 逐行注释：设置或更新 vector_scores 的值。
        bm25_scores_by_key = {result_key(item): item.score for item in bm25_results if item.score > 0}  # 逐行注释：设置或更新 bm25_scores_by_key 的值。
        normalized_vector = normalize_scores(vector_scores)  # 逐行注释：设置或更新 normalized_vector 的值。
        normalized_bm25 = normalize_scores(bm25_scores_by_key)  # 逐行注释：设置或更新 normalized_bm25 的值。

        for item in [*vector_results, *bm25_results]:  # 逐行注释：遍历集合并逐项处理。
            key = result_key(item)  # 逐行注释：设置或更新 key 的值。
            candidate = candidates.get(key)  # 逐行注释：设置或更新 candidate 的值。
            if candidate is None:  # 逐行注释：满足条件时进入该分支。
                candidate = RetrievalCandidate(result=item)  # 逐行注释：设置或更新 candidate 的值。
                candidates[key] = candidate  # 逐行注释：设置或更新 candidates[key] 的值。
            candidate.vector_score = max(candidate.vector_score, normalized_vector.get(key, 0.0))  # 逐行注释：设置或更新 candidate.vector_score 的值。
            candidate.bm25_score = max(candidate.bm25_score, normalized_bm25.get(key, 0.0))  # 逐行注释：设置或更新 candidate.bm25_score 的值。

        if not candidates:  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。

        # 如果向量召回没有结果，就自动把权重交给 BM25，避免除以零或空融合。
        vector_weight = max(0.0, self.settings.knowledge_hybrid_vector_weight) if vector_results else 0.0  # 逐行注释：设置或更新 vector_weight 的值。
        bm25_weight = max(0.0, self.settings.knowledge_hybrid_bm25_weight)  # 逐行注释：设置或更新 bm25_weight 的值。
        if vector_weight == 0.0 and bm25_weight == 0.0:  # 逐行注释：满足条件时进入该分支。
            bm25_weight = 1.0  # 逐行注释：设置或更新 bm25_weight 的值。
        total_weight = vector_weight + bm25_weight  # 逐行注释：设置或更新 total_weight 的值。

        fused = []  # 逐行注释：设置或更新 fused 的值。
        for candidate in candidates.values():  # 逐行注释：遍历集合并逐项处理。
            score = (  # 逐行注释：设置或更新 score 的值。
                candidate.vector_score * vector_weight  # 逐行注释：执行当前业务语句。
                + candidate.bm25_score * bm25_weight  # 逐行注释：执行当前业务语句。
            ) / total_weight  # 逐行注释：执行当前业务语句。
            fused.append(replace_score(candidate.result, score))  # 逐行注释：调用 append 完成当前操作。

        fused.sort(key=lambda item: item.score, reverse=True)  # 逐行注释：设置或更新 fused.sort(key 的值。
        fused = fused[:self._candidate_k(top_k)]  # 逐行注释：设置或更新 fused 的值。
        return self._rerank(query, fused, top_k)  # 逐行注释：返回当前计算结果。

    def _rerank(self, query: str, candidates: list[SearchResult], top_k: int) -> list[SearchResult]:  # 逐行注释：定义函数 _rerank。
        # rerank 只用本地词面特征，避免额外模型依赖影响演示稳定性。
        if not self.settings.knowledge_rerank_enabled:  # 逐行注释：满足条件时进入该分支。
            return candidates[:top_k]  # 逐行注释：返回当前计算结果。
        reranked = [  # 逐行注释：设置或更新 reranked 的值。
            replace_score(item, rerank_score(query, item.content, item.score))  # 逐行注释：调用 replace_score 完成当前操作。
            for item in candidates  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。
        reranked.sort(key=lambda item: item.score, reverse=True)  # 逐行注释：设置或更新 reranked.sort(key 的值。
        return reranked[:top_k]  # 逐行注释：返回当前计算结果。

    def _candidate_k(self, top_k: int) -> int:  # 逐行注释：定义函数 _candidate_k。
        return max(top_k, self.settings.knowledge_candidate_k)  # 逐行注释：返回当前计算结果。

    def _retrieve_vector(self, query: str, top_k: int) -> list[SearchResult]:  # 逐行注释：定义函数 _retrieve_vector。
        # 向量检索前会懒同步索引，确保数据库切块与 Chroma 中的 id 对齐。
        if not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。
        try:  # 逐行注释：开始捕获可能出现的异常。
            self._ensure_vector_index()  # 逐行注释：调用当前对象的方法完成处理。
            query_embedding = self.vector_store.embed_texts([query])[0]  # 逐行注释：设置或更新 query_embedding 的值。
            hits = self.vector_store.query(query_embedding, top_k)  # 逐行注释：设置或更新 hits 的值。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            self._handle_vector_error("retrieve", exc)  # 逐行注释：调用当前对象的方法完成处理。
            return []  # 逐行注释：返回当前计算结果。
        results = []  # 逐行注释：设置或更新 results 的值。
        for hit in hits:  # 逐行注释：遍历集合并逐项处理。
            chunk = self.db.get(KnowledgeChunk, hit.chunk_id) if hit.chunk_id is not None else None  # 逐行注释：设置或更新 chunk 的值。
            results.append(  # 逐行注释：开始构造当前多行表达式。
                SearchResult(  # 逐行注释：开始构造当前多行表达式。
                    chunk.id if chunk is not None else hit.chunk_id,  # 逐行注释：提供当前集合或参数中的一个元素。
                    chunk.source if chunk is not None else hit.source,  # 逐行注释：提供当前集合或参数中的一个元素。
                    chunk.content if chunk is not None else hit.content,  # 逐行注释：提供当前集合或参数中的一个元素。
                    hit.score,  # 逐行注释：提供当前集合或参数中的一个元素。
                )  # 逐行注释：结束当前多行表达式。
            )  # 逐行注释：结束当前多行表达式。
        return results  # 逐行注释：返回当前计算结果。

    def _ensure_vector_index(self) -> None:  # 逐行注释：定义函数 _ensure_vector_index。
        # 查询时发现索引缺失或不一致，就用数据库切块重新同步 Chroma。
        rows = self.db.query(KnowledgeChunk).order_by(KnowledgeChunk.source.asc(), KnowledgeChunk.source_index.asc()).all()  # 逐行注释：设置或更新 rows 的值。
        if not rows:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        if (  # 逐行注释：满足条件时进入该分支。
            self.vector_store.count() == len(rows)  # 逐行注释：调用当前对象的方法完成处理。
            and all(row.embedding_json for row in rows)  # 逐行注释：调用 all 完成当前操作。
            and self.vector_store.has_exact_chunk_ids(rows)  # 逐行注释：调用 has_exact_chunk_ids 完成当前操作。
        ):  # 逐行注释：开始一个新的代码块。
            return  # 逐行注释：结束当前函数并返回空值。
        self._sync_vector_chunks(rows)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。

    def _delete_vector_source(self, source: str) -> None:  # 逐行注释：定义函数 _delete_vector_source。
        if not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            self.vector_store.delete_source(source)  # 逐行注释：调用当前对象的方法完成处理。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            self._handle_vector_error("delete_source", exc)  # 逐行注释：调用当前对象的方法完成处理。

    def _index_vector_chunks(self, chunks: list[KnowledgeChunk]) -> None:  # 逐行注释：定义函数 _index_vector_chunks。
        if not chunks or not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            embeddings = self._embeddings_for_chunks(chunks)  # 逐行注释：设置或更新 embeddings 的值。
            for chunk, embedding in zip(chunks, embeddings):  # 逐行注释：遍历集合并逐项处理。
                chunk.embedding_json = json.dumps(embedding, separators=(",", ":"))  # 逐行注释：设置或更新 chunk.embedding_json 的值。
            self.vector_store.upsert_chunks(chunks, embeddings)  # 逐行注释：调用当前对象的方法完成处理。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            self._handle_vector_error("index", exc)  # 逐行注释：调用当前对象的方法完成处理。

    def _sync_vector_chunks(self, chunks: list[KnowledgeChunk]) -> None:  # 逐行注释：定义函数 _sync_vector_chunks。
        if not chunks or not self.vector_store.can_embed:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            embeddings = self._embeddings_for_chunks(chunks)  # 逐行注释：设置或更新 embeddings 的值。
            for chunk, embedding in zip(chunks, embeddings):  # 逐行注释：遍历集合并逐项处理。
                chunk.embedding_json = json.dumps(embedding, separators=(",", ":"))  # 逐行注释：设置或更新 chunk.embedding_json 的值。
            self.vector_store.sync_chunks(chunks, embeddings)  # 逐行注释：调用当前对象的方法完成处理。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            self._handle_vector_error("sync", exc)  # 逐行注释：调用当前对象的方法完成处理。

    def _embeddings_for_chunks(self, chunks: list[KnowledgeChunk]) -> list[list[float]]:  # 逐行注释：定义函数 _embeddings_for_chunks。
        # 优先复用数据库缓存的 embedding_json，只为缺失的切块请求 embedding。
        embeddings: list[list[float] | None] = []  # 逐行注释：设置或更新 embeddings 的值。
        missing_indexes = []  # 逐行注释：设置或更新 missing_indexes 的值。
        missing_texts = []  # 逐行注释：设置或更新 missing_texts 的值。
        for index, chunk in enumerate(chunks):  # 逐行注释：遍历集合并逐项处理。
            embedding = parse_embedding(chunk.embedding_json)  # 逐行注释：设置或更新 embedding 的值。
            embeddings.append(embedding)  # 逐行注释：调用 append 完成当前操作。
            if embedding is None:  # 逐行注释：满足条件时进入该分支。
                missing_indexes.append(index)  # 逐行注释：调用 append 完成当前操作。
                missing_texts.append(chunk.content)  # 逐行注释：调用 append 完成当前操作。
        if missing_texts:  # 逐行注释：满足条件时进入该分支。
            new_embeddings = self.vector_store.embed_texts(missing_texts)  # 逐行注释：设置或更新 new_embeddings 的值。
            for index, embedding in zip(missing_indexes, new_embeddings):  # 逐行注释：遍历集合并逐项处理。
                embeddings[index] = embedding  # 逐行注释：设置或更新 embeddings[index] 的值。
        resolved = [embedding for embedding in embeddings if embedding is not None]  # 逐行注释：设置或更新 resolved 的值。
        if len(resolved) != len(chunks):  # 逐行注释：满足条件时进入该分支。
            raise ValueError("Embedding response count did not match knowledge chunks.")  # 逐行注释：抛出异常并中断当前流程。
        return resolved  # 逐行注释：返回当前计算结果。

    def _handle_vector_error(self, action: str, exc: Exception) -> None:  # 逐行注释：定义函数 _handle_vector_error。
        # production 可设置 knowledge_vector_required=true 让向量故障直接暴露；默认演示环境降级。
        if self.settings.knowledge_vector_required:  # 逐行注释：满足条件时进入该分支。
            raise exc  # 逐行注释：抛出异常并中断当前流程。
        logger.warning(  # 逐行注释：记录当前运行状态或异常信息。
            "%s %s failed; falling back to %s: %s",  # 逐行注释：提供当前集合或参数中的一个元素。
            PRIMARY_RETRIEVAL_LABEL,  # 逐行注释：提供当前集合或参数中的一个元素。
            action,  # 逐行注释：提供当前集合或参数中的一个元素。
            FALLBACK_RETRIEVAL_LABEL,  # 逐行注释：提供当前集合或参数中的一个元素。
            exc,  # 逐行注释：提供当前集合或参数中的一个元素。
        )  # 逐行注释：结束当前多行表达式。

    def _expand_best(self, ranked: list[SearchResult], top_k: int) -> list[SearchResult]:  # 逐行注释：定义函数 _expand_best。
        # 最相关切块向前后各扩一块，让最终回答拿到更完整的上下文。
        if not ranked:  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。
        best = ranked[0]  # 逐行注释：设置或更新 best 的值。
        expanded = self._expand(best)  # 逐行注释：设置或更新 expanded 的值。
        results = [expanded]  # 逐行注释：设置或更新 results 的值。
        for item in ranked[1:]:  # 逐行注释：遍历集合并逐项处理。
            if item.chunk_id != expanded.chunk_id and len(results) < top_k:  # 逐行注释：满足条件时进入该分支。
                results.append(item)  # 逐行注释：调用 append 完成当前操作。
        return results  # 逐行注释：返回当前计算结果。

    def _expand(self, result: SearchResult) -> SearchResult:  # 逐行注释：定义函数 _expand。
        if result.chunk_id is None:  # 逐行注释：满足条件时进入该分支。
            return result  # 逐行注释：返回当前计算结果。
        chunk = self.db.get(KnowledgeChunk, result.chunk_id)  # 逐行注释：设置或更新 chunk 的值。
        if chunk is None:  # 逐行注释：满足条件时进入该分支。
            return result  # 逐行注释：返回当前计算结果。
        neighbors = (  # 逐行注释：设置或更新 neighbors 的值。
            self.db.query(KnowledgeChunk)  # 逐行注释：调用当前对象的方法完成处理。
            .filter(KnowledgeChunk.source == chunk.source)  # 逐行注释：调用 filter 完成当前操作。
            .filter(KnowledgeChunk.source_index >= max(0, chunk.source_index - 1))  # 逐行注释：调用 filter 完成当前操作。
            .filter(KnowledgeChunk.source_index <= chunk.source_index + 1)  # 逐行注释：调用 filter 完成当前操作。
            .order_by(KnowledgeChunk.source_index.asc())  # 逐行注释：调用 order_by 完成当前操作。
            .all()  # 逐行注释：调用 all 完成当前操作。
        )  # 逐行注释：结束当前多行表达式。
        return SearchResult(chunk.id, chunk.source, "\n\n".join(item.content for item in neighbors), result.score)  # 逐行注释：返回当前计算结果。


def chunk_text(content: str, size: int, overlap: int) -> list[str]:  # 逐行注释：定义函数 chunk_text。
    # 简单滑窗切块，overlap 保留跨块上下文，适合 Markdown 知识库。
    text = re.sub(r"\s+", " ", content or "").strip()  # 逐行注释：设置或更新 text 的值。
    if not text:  # 逐行注释：满足条件时进入该分支。
        return []  # 逐行注释：返回当前计算结果。
    chunks = []  # 逐行注释：设置或更新 chunks 的值。
    start = 0  # 逐行注释：设置或更新 start 的值。
    step = max(1, size - overlap)  # 逐行注释：设置或更新 step 的值。
    while start < len(text):  # 逐行注释：在条件成立时持续循环。
        chunks.append(text[start:start + size])  # 逐行注释：调用 append 完成当前操作。
        start += step  # 逐行注释：设置或更新 start 的值。
    return chunks  # 逐行注释：返回当前计算结果。


def hybrid_score(query: str, content: str) -> float:  # 逐行注释：定义函数 hybrid_score。
    return token_cosine(query, content) * 0.75 + keyword_score(query, content) * 0.25  # 逐行注释：返回当前计算结果。


def bm25_scores(query: str, chunks: list[KnowledgeChunk]) -> dict[int, float]:  # 逐行注释：定义函数 bm25_scores。
    # 轻量 BM25 实现，不依赖外部搜索引擎，适合本地演示和单元测试。
    query_terms = counts(tokenize(query))  # 逐行注释：设置或更新 query_terms 的值。
    if not query_terms or not chunks:  # 逐行注释：满足条件时进入该分支。
        return {}  # 逐行注释：返回当前计算结果。

    documents = []  # 逐行注释：设置或更新 documents 的值。
    doc_freqs: dict[str, int] = {}  # 逐行注释：设置或更新 doc_freqs 的值。
    for chunk in chunks:  # 逐行注释：遍历集合并逐项处理。
        if chunk.id is None:  # 逐行注释：满足条件时进入该分支。
            continue  # 逐行注释：跳过本轮循环剩余逻辑。
        token_counts = counts(tokenize(chunk.content))  # 逐行注释：设置或更新 token_counts 的值。
        documents.append((chunk.id, token_counts, sum(token_counts.values())))  # 逐行注释：调用 append 完成当前操作。
        for term in token_counts:  # 逐行注释：遍历集合并逐项处理。
            doc_freqs[term] = doc_freqs.get(term, 0) + 1  # 逐行注释：设置或更新 doc_freqs[term] 的值。

    total_docs = len(documents)  # 逐行注释：设置或更新 total_docs 的值。
    if total_docs == 0:  # 逐行注释：满足条件时进入该分支。
        return {}  # 逐行注释：返回当前计算结果。
    average_length = sum(length for _, _, length in documents) / total_docs or 1.0  # 逐行注释：设置或更新 average_length 的值。
    k1 = 1.5  # 逐行注释：设置或更新 k1 的值。
    b = 0.75  # 逐行注释：设置或更新 b 的值。
    scores: dict[int, float] = {}  # 逐行注释：设置或更新 scores 的值。

    for chunk_id, token_counts, doc_length in documents:  # 逐行注释：遍历集合并逐项处理。
        score = 0.0  # 逐行注释：设置或更新 score 的值。
        length_norm = k1 * (1.0 - b + b * doc_length / average_length)  # 逐行注释：设置或更新 length_norm 的值。
        for term, query_frequency in query_terms.items():  # 逐行注释：遍历集合并逐项处理。
            term_frequency = token_counts.get(term, 0)  # 逐行注释：设置或更新 term_frequency 的值。
            if term_frequency == 0:  # 逐行注释：满足条件时进入该分支。
                continue  # 逐行注释：跳过本轮循环剩余逻辑。
            doc_frequency = doc_freqs.get(term, 0)  # 逐行注释：设置或更新 doc_frequency 的值。
            idf = math.log(1.0 + (total_docs - doc_frequency + 0.5) / (doc_frequency + 0.5))  # 逐行注释：设置或更新 idf 的值。
            query_boost = 1.0 + math.log(query_frequency)  # 逐行注释：设置或更新 query_boost 的值。
            score += idf * query_boost * (term_frequency * (k1 + 1.0)) / (term_frequency + length_norm)  # 逐行注释：设置或更新 score 的值。
        if score > 0:  # 逐行注释：满足条件时进入该分支。
            scores[chunk_id] = score  # 逐行注释：设置或更新 scores[chunk_id] 的值。
    return scores  # 逐行注释：返回当前计算结果。


def rerank_score(query: str, content: str, base_score: float) -> float:  # 逐行注释：定义函数 rerank_score。
    # 融合分数后再加入词覆盖率、短语命中等特征，提升中文短查询的排序稳定性。
    lexical = hybrid_score(query, content)  # 逐行注释：设置或更新 lexical 的值。
    coverage = query_token_coverage(query, content)  # 逐行注释：设置或更新 coverage 的值。
    phrase = phrase_score(query, content)  # 逐行注释：设置或更新 phrase 的值。
    return base_score * 0.55 + lexical * 0.25 + coverage * 0.15 + phrase * 0.05  # 逐行注释：返回当前计算结果。


def query_token_coverage(query: str, content: str) -> float:  # 逐行注释：定义函数 query_token_coverage。
    query_tokens = set(tokenize(query))  # 逐行注释：设置或更新 query_tokens 的值。
    if not query_tokens:  # 逐行注释：满足条件时进入该分支。
        return 0.0  # 逐行注释：返回当前计算结果。
    content_tokens = set(tokenize(content))  # 逐行注释：设置或更新 content_tokens 的值。
    return len(query_tokens & content_tokens) / len(query_tokens)  # 逐行注释：返回当前计算结果。


def phrase_score(query: str, content: str) -> float:  # 逐行注释：定义函数 phrase_score。
    normalized_query = compact_text(query)  # 逐行注释：设置或更新 normalized_query 的值。
    if not normalized_query:  # 逐行注释：满足条件时进入该分支。
        return 0.0  # 逐行注释：返回当前计算结果。
    normalized_content = compact_text(content)  # 逐行注释：设置或更新 normalized_content 的值。
    if normalized_query in normalized_content:  # 逐行注释：满足条件时进入该分支。
        return 1.0  # 逐行注释：返回当前计算结果。
    return keyword_score(query, content)  # 逐行注释：返回当前计算结果。


def compact_text(text: str) -> str:  # 逐行注释：定义函数 compact_text。
    return re.sub(r"\s+", "", text.lower())  # 逐行注释：返回当前计算结果。


def normalize_scores(scores: dict[Hashable, float]) -> dict[Hashable, float]:  # 逐行注释：定义函数 normalize_scores。
    positives = [score for score in scores.values() if score > 0]  # 逐行注释：设置或更新 positives 的值。
    if not positives:  # 逐行注释：满足条件时进入该分支。
        return {key: 0.0 for key in scores}  # 逐行注释：返回当前计算结果。
    lowest = min(positives)  # 逐行注释：设置或更新 lowest 的值。
    highest = max(positives)  # 逐行注释：设置或更新 highest 的值。
    if math.isclose(lowest, highest):  # 逐行注释：满足条件时进入该分支。
        return {key: 1.0 if score > 0 else 0.0 for key, score in scores.items()}  # 逐行注释：返回当前计算结果。
    return {  # 逐行注释：返回当前计算结果。
        key: (score - lowest) / (highest - lowest) if score > 0 else 0.0  # 逐行注释：调用 当前函数 完成当前操作。
        for key, score in scores.items()  # 逐行注释：遍历集合并逐项处理。
    }  # 逐行注释：结束当前多行表达式。


def result_key(result: SearchResult) -> Hashable:  # 逐行注释：定义函数 result_key。
    return result.chunk_id if result.chunk_id is not None else (result.source, result.content)  # 逐行注释：返回当前计算结果。


def replace_score(result: SearchResult, score: float) -> SearchResult:  # 逐行注释：定义函数 replace_score。
    return SearchResult(result.chunk_id, result.source, result.content, score)  # 逐行注释：返回当前计算结果。


def parse_embedding(raw: str | None) -> list[float] | None:  # 逐行注释：定义函数 parse_embedding。
    if not raw:  # 逐行注释：满足条件时进入该分支。
        return None  # 逐行注释：返回当前计算结果。
    try:  # 逐行注释：开始捕获可能出现的异常。
        data = json.loads(raw)  # 逐行注释：设置或更新 data 的值。
    except json.JSONDecodeError:  # 逐行注释：处理指定异常情况。
        return None  # 逐行注释：返回当前计算结果。
    if not isinstance(data, list) or not data:  # 逐行注释：满足条件时进入该分支。
        return None  # 逐行注释：返回当前计算结果。
    if not all(isinstance(item, (int, float)) for item in data):  # 逐行注释：满足条件时进入该分支。
        return None  # 逐行注释：返回当前计算结果。
    return [float(item) for item in data]  # 逐行注释：返回当前计算结果。


def tokenize(text: str) -> list[str]:  # 逐行注释：定义函数 tokenize。
    # 英文按词切，中文按单字和 bigram 切，兼顾中英文混合查询。
    words = re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]", text.lower())  # 逐行注释：设置或更新 words 的值。
    grams = words[:]  # 逐行注释：设置或更新 grams 的值。
    compact = "".join(ch for ch in text.lower() if "\u4e00" <= ch <= "\u9fff")  # 逐行注释：调用 join 完成当前操作。
    grams.extend(compact[i:i + 2] for i in range(max(0, len(compact) - 1)))  # 逐行注释：调用 extend 完成当前操作。
    return [item for item in grams if item.strip()]  # 逐行注释：返回当前计算结果。


def token_cosine(left: str, right: str) -> float:  # 逐行注释：定义函数 token_cosine。
    left_counts = counts(tokenize(left))  # 逐行注释：设置或更新 left_counts 的值。
    right_counts = counts(tokenize(right))  # 逐行注释：设置或更新 right_counts 的值。
    if not left_counts or not right_counts:  # 逐行注释：满足条件时进入该分支。
        return 0.0  # 逐行注释：返回当前计算结果。
    dot = sum(value * right_counts.get(key, 0) for key, value in left_counts.items())  # 逐行注释：设置或更新 dot 的值。
    left_norm = math.sqrt(sum(value * value for value in left_counts.values()))  # 逐行注释：设置或更新 left_norm 的值。
    right_norm = math.sqrt(sum(value * value for value in right_counts.values()))  # 逐行注释：设置或更新 right_norm 的值。
    return 0.0 if left_norm == 0 or right_norm == 0 else dot / (left_norm * right_norm)  # 逐行注释：返回当前计算结果。


def keyword_score(query: str, content: str) -> float:  # 逐行注释：定义函数 keyword_score。
    terms = [term for term in re.split(r"[\s，。！？、；：,.!?;:]+", query.lower()) if len(term) >= 2]  # 逐行注释：调用 split 完成当前操作。
    if not terms:  # 逐行注释：满足条件时进入该分支。
        return 0.0  # 逐行注释：返回当前计算结果。
    lower = content.lower()  # 逐行注释：设置或更新 lower 的值。
    matched = sum(1 for term in terms if term in lower)  # 逐行注释：设置或更新 matched 的值。
    return min(1.0, matched / len(terms))  # 逐行注释：返回当前计算结果。


def counts(values: list[str]) -> dict[str, int]:  # 逐行注释：定义函数 counts。
    result: dict[str, int] = {}  # 逐行注释：设置或更新 result 的值。
    for value in values:  # 逐行注释：遍历集合并逐项处理。
        result[value] = result.get(value, 0) + 1  # 逐行注释：设置或更新 result[value] 的值。
    return result  # 逐行注释：返回当前计算结果。


def extract_pdf(data: bytes) -> str:  # 逐行注释：定义函数 extract_pdf。
    # 文件上传入口只需要纯文本，PDF 页面文本在这里拼接成一个文档。
    from io import BytesIO  # 逐行注释：从 io 导入当前文件需要的对象。

    reader = PdfReader(BytesIO(data))  # 逐行注释：设置或更新 reader 的值。
    return "\n".join(page.extract_text() or "" for page in reader.pages)  # 逐行注释：返回当前计算结果。
