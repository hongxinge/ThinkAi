"""Agent记忆系统 - 长期记忆和跨会话记忆"""
from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any
from datetime import datetime
import json
import uuid
import os
from pathlib import Path
from pydantic import BaseModel, Field


class MemoryItem(BaseModel):
    """记忆项"""

    id: str = ""
    content: str
    memory_type: str = "fact"
    importance: float = 0.5
    timestamp: datetime = Field(default_factory=datetime.now)
    source: str = "conversation"
    tags: List[str] = Field(default_factory=list)
    access_count: int = 0
    last_accessed: datetime = Field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryItem":
        return cls(
            id=data.get("id", ""),
            content=data["content"],
            memory_type=data.get("memory_type", "fact"),
            importance=data.get("importance", 0.5),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            source=data.get("source", "conversation"),
            tags=data.get("tags", []),
            access_count=data.get("access_count", 0),
            last_accessed=datetime.fromisoformat(data["last_accessed"]),
        )

    def __repr__(self) -> str:
        preview = self.content[:50] + ("..." if len(self.content) > 50 else "")
        return f"MemoryItem(content='{preview}', type={self.memory_type}, importance={self.importance})"


class MemoryStore(ABC):
    """记忆存储后端 - 抽象接口"""

    @abstractmethod
    async def save(self, memory: MemoryItem) -> str:
        raise NotImplementedError

    @abstractmethod
    async def get(self, memory_id: str) -> Optional[MemoryItem]:
        raise NotImplementedError

    @abstractmethod
    async def search(self, query: str, limit: int = 10) -> List[MemoryItem]:
        raise NotImplementedError

    @abstractmethod
    async def list_by_type(self, memory_type: str, limit: int = 50) -> List[MemoryItem]:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, memory_id: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def clear(self) -> None:
        raise NotImplementedError


class FileMemoryStore(MemoryStore):
    """基于文件的记忆存储 - 简单持久化"""

    def __init__(self, base_path: str = "./memory"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self._memories: Dict[str, MemoryItem] = {}
        self._dirty: bool = False
        self._load()

    def _load(self):
        """从文件加载记忆"""
        memory_file = self.base_path / "memories.json"
        if memory_file.exists():
            with open(memory_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                for item_data in data:
                    memory = MemoryItem.from_dict(item_data)
                    if not memory.id:
                        memory.id = uuid.uuid4().hex
                    self._memories[memory.id] = memory

    def _save_to_file(self):
        """保存到文件（独立临时文件 + 原子替换）。

        并发写入各自使用不同的临时文件，os.replace 保证 memories.json
        始终是某一次完整快照，不会出现写一半被读到的损坏 JSON。
        """
        memory_file = self.base_path / "memories.json"
        tmp_file = self.base_path / f".memories.{uuid.uuid4().hex}.tmp"
        data = [m.to_dict() for m in self._memories.values()]
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, memory_file)
        self._dirty = False

    def _persist(self) -> None:
        """立即落盘(写穿透)。失败时保留脏标记,等待下次重试或显式flush()"""
        try:
            self._save_to_file()
        except OSError:
            self._dirty = True

    async def save(self, memory: MemoryItem) -> str:
        memory_id = uuid.uuid4().hex
        memory.id = memory_id
        self._memories[memory_id] = memory
        self._persist()
        return memory_id

    async def get(self, memory_id: str) -> Optional[MemoryItem]:
        return self._memories.get(memory_id)

    async def search(self, query: str, limit: int = 10) -> List[MemoryItem]:
        query_lower = query.lower()
        results = []
        for memory in self._memories.values():
            if query_lower in memory.content.lower() or query_lower in " ".join(memory.tags).lower():
                results.append(memory)
        results.sort(key=lambda m: m.importance * (1 + m.access_count * 0.1), reverse=True)
        for m in results[:limit]:
            m.access_count += 1
            m.last_accessed = datetime.now()
        self._persist()
        return results[:limit]

    async def list_by_type(self, memory_type: str, limit: int = 50) -> List[MemoryItem]:
        results = [m for m in self._memories.values() if m.memory_type == memory_type]
        results.sort(key=lambda m: m.importance, reverse=True)
        return results[:limit]

    async def delete(self, memory_id: str) -> bool:
        if memory_id in self._memories:
            del self._memories[memory_id]
            self._persist()
            return True
        return False

    async def clear(self) -> None:
        self._memories.clear()
        self._persist()

    def flush(self) -> None:
        """将脏数据显式写入磁盘(写穿透模式下通常无需手动调用,保留用于兜底)"""
        if self._dirty:
            self._save_to_file()


class MemoryManager:
    """记忆管理器 - 统一记忆接口"""

    def __init__(
        self,
        store: Optional[MemoryStore] = None,
        max_memories: int = 100,
        enable_forgetting: bool = True,
        forgetting_threshold: float = 0.2,
    ):
        self.store = store or FileMemoryStore()
        self.max_memories = max_memories
        self.enable_forgetting = enable_forgetting
        self.forgetting_threshold = forgetting_threshold

    async def remember(
        self,
        content: str,
        memory_type: str = "fact",
        importance: float = 0.5,
        source: str = "conversation",
        tags: Optional[List[str]] = None,
    ) -> str:
        """记住信息"""
        memory = MemoryItem(
            content=content,
            memory_type=memory_type,
            importance=importance,
            source=source,
            tags=tags or [],
        )
        memory_id = await self.store.save(memory)
        await self._cleanup_if_needed()
        return memory_id

    async def recall(self, query: str, limit: int = 10) -> List[MemoryItem]:
        """回忆/检索记忆"""
        return await self.store.search(query, limit=limit)

    async def get_facts(self, limit: int = 20) -> List[MemoryItem]:
        """获取事实记忆"""
        return await self.store.list_by_type("fact", limit=limit)

    async def get_preferences(self, limit: int = 20) -> List[MemoryItem]:
        """获取偏好记忆"""
        return await self.store.list_by_type("preference", limit=limit)

    async def get_experiences(self, limit: int = 20) -> List[MemoryItem]:
        """获取经验记忆"""
        return await self.store.list_by_type("experience", limit=limit)

    async def forget_low_importance(self) -> int:
        """遗忘低重要性记忆"""
        all_memories = []
        for memory_type in ["fact", "preference", "experience", "context"]:
            all_memories.extend(await self.store.list_by_type(memory_type, limit=1000))

        to_delete = [m for m in all_memories if m.importance < self.forgetting_threshold and m.access_count == 0]

        deleted = 0
        for memory in to_delete:
            if memory.id and await self.store.delete(memory.id):
                deleted += 1

        return deleted

    async def build_context_prompt(self, query: str, max_tokens: int = 1000) -> str:
        """构建记忆上下文Prompt"""
        relevant = await self.recall(query, limit=10)
        if not relevant:
            return ""

        context_lines = ["# 相关记忆\n"]
        total_len = len(context_lines[0])

        for i, memory in enumerate(relevant):
            line = f"{i+1}. [{memory.memory_type}] {memory.content}\n"
            if total_len + len(line) > max_tokens:
                break
            context_lines.append(line)
            total_len += len(line)

        return "".join(context_lines)

    async def _cleanup_if_needed(self):
        """清理超出容量的记忆"""
        all_memories = []
        for memory_type in ["fact", "preference", "experience", "context"]:
            all_memories.extend(await self.store.list_by_type(memory_type, limit=1000))

        if len(all_memories) > self.max_memories:
            all_memories.sort(key=lambda m: m.importance + m.access_count * 0.2)
            excess = all_memories[:len(all_memories) - self.max_memories]
            for memory in excess:
                if memory.id:
                    await self.store.delete(memory.id)

    async def get_stats(self) -> Dict[str, Any]:
        """获取记忆统计信息"""
        stats = {"total": 0, "by_type": {}, "avg_importance": 0.0}
        type_counts: Dict[str, int] = {}
        total_importance = 0.0

        for memory_type in ["fact", "preference", "experience", "context"]:
            memories = await self.store.list_by_type(memory_type, limit=1000)
            type_counts[memory_type] = len(memories)
            stats["total"] += len(memories)
            total_importance += sum(m.importance for m in memories)

        stats["by_type"] = type_counts
        if stats["total"] > 0:
            stats["avg_importance"] = total_importance / stats["total"]

        return stats
