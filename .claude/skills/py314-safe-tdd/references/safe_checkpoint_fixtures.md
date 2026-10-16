# Python 3.14 Safe Testing Fixtures & Recipes

Tổng hợp các mẫu fixture và test pattern chuẩn hóa để phòng chống crash Segmentation Fault và đảm bảo kiểm thử hộp đen.

---

## 1. LangGraph In-Memory Checkpointer (Dành cho Unit Tests)

Dành cho 95% các bài unit test kiểm tra logic luồng và chuyển trạng thái node:

```python
import pytest
from langgraph.checkpoint.memory import MemorySaver
from brain_research.graph.workflow import build_workflow

@pytest.fixture
def memory_checkpointer():
    """In-memory checkpointer tuyệt đối an toàn trên Python 3.14."""
    return MemorySaver()

def test_workflow_execution(memory_checkpointer):
    graph = build_workflow(checkpointer=memory_checkpointer)
    config = {"configurable": {"thread_id": "test-thread-1"}}
    state = graph.invoke({"run_id": "test-run"}, config=config)
    assert state["status"] in ("RUNNING", "COMPLETED")
```

---

## 2. Durable SQLite Checkpointer (Dành cho Integration/Acceptance Tests)

Khi cần kiểm thử khả năng phục hồi (restart/resume) sau khi process bị ngắt:

```python
from pathlib import Path
import pytest
from brain_research.persistence.checkpoint import sqlite_checkpointer
from brain_research.graph.workflow import build_workflow

def test_graph_restart_resumes_after_checkpoint(tmp_path: Path):
    db_file = str(tmp_path / "test_checkpoints.sqlite")
    
    # Bắt buộc dùng sqlite_checkpointer helper có bọc PickleCheckpointSerializer
    with sqlite_checkpointer(db_file) as checkpointer:
        graph = build_workflow(checkpointer=checkpointer)
        config = {"configurable": {"thread_id": "thread-resume-1"}}
        graph.invoke({"run_id": "run-1"}, config=config)

    # Khởi động lại đồ thị từ file sqlite cũ (Zero-segfault)
    with sqlite_checkpointer(db_file) as resumed_checkpointer:
        restarted_graph = build_workflow(checkpointer=resumed_checkpointer)
        resumed_state = restarted_graph.get_state(config)
        assert resumed_state.values["run_id"] == "run-1"
```

---

## 3. Mock LLM Client Protocol Pattern

Khi kiểm thử các Application Service gọi LLM (như `AlphaGenerator` hay `Strategist`):

```python
import pytest
from brain_research.application.llm import LLMClientProtocol

class MockDeterministicLLMClient(LLMClientProtocol):
    """Mock client thỏa mãn 100% LLMClientProtocol không phụ thuộc mạng."""
    
    def __init__(self, canned_response: str) -> None:
        self.canned_response = canned_response
        self.calls: list[dict] = []

    async def acomplete(self, prompt: str, **kwargs) -> str:
        self.calls.append({"prompt": prompt, "kwargs": kwargs})
        return self.canned_response

@pytest.mark.asyncio
async def test_generation_service_with_mock_client():
    mock_client = MockDeterministicLLMClient(
        canned_response='{"expression": "rank(close)", "rationale": "test"}'
    )
    # Test qua interface DTO bất biến
    # assert output đúng contract
```
