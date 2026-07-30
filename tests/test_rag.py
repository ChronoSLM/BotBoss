import os
from pathlib import Path
from unittest.mock import patch, MagicMock

from devboss.config import DevbossConfig
from devboss.tools.rag import _chunk_file

def test_chunk_file_splits_correctly(tmp_path):
    test_file = tmp_path / "test.py"
    # Create a dummy python file with multiple lines
    content = "line1\n" * 100
    test_file.write_text(content, encoding="utf-8")
    
    chunks = _chunk_file(test_file, max_chars=100)
    assert len(chunks) > 1
    # Each chunk should be roughly <= 100 chars (except maybe the last one slightly, but splitting logic ensures it doesn't exceed too much)
    assert len(chunks[0]) <= 105

@patch("devboss.tools.rag.chromadb.PersistentClient")
def test_search_codebase_handles_missing_collection(mock_chroma):
    from devboss.tools.rag import search_codebase
    mock_client = MagicMock()
    mock_chroma.return_value = mock_client
    
    # Simulate get_collection raising an exception (collection not found)
    mock_client.get_collection.side_effect = Exception("Not found")
    
    config = DevbossConfig()
    result = search_codebase(config, Path("."), "test query")
    assert result == ""

def test_chunk_file_edge_cases(tmp_path):
    # Missing file
    missing = tmp_path / "missing.py"
    assert _chunk_file(missing) == []
    
    # Empty file
    empty = tmp_path / "empty.py"
    empty.write_text("", encoding="utf-8")
    chunks = _chunk_file(empty)
    assert chunks == [""] or chunks == []

@patch("devboss.tools.rag.chromadb.PersistentClient")
def test_index_repo_filters(mock_chroma, tmp_path):
    from devboss.tools.rag import index_repo
    
    # Create mock directories and files
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "good.py").write_text("def hello(): pass")
    
    venv = repo / ".venv"
    venv.mkdir()
    (venv / "bad.py").write_text("def ignore(): pass")
    
    config = DevbossConfig()
    mock_client = MagicMock()
    mock_chroma.return_value = mock_client
    mock_collection = MagicMock()
    mock_client.get_or_create_collection.return_value = mock_collection
    
    index_repo(config, repo)
    
    # Should only upsert the good.py
    assert mock_collection.upsert.call_count == 1
    args, kwargs = mock_collection.upsert.call_args
    assert len(kwargs["documents"]) == 1
    assert "good.py" in kwargs["metadatas"][0]["file"]

@patch("devboss.tools.rag.chromadb.PersistentClient")
def test_search_codebase_success(mock_chroma):
    from devboss.tools.rag import search_codebase
    mock_client = MagicMock()
    mock_chroma.return_value = mock_client
    
    mock_collection = MagicMock()
    mock_client.get_collection.return_value = mock_collection
    mock_collection.count.return_value = 1
    
    mock_collection.query.return_value = {
        "documents": [["def foo(): pass"]],
        "metadatas": [[{"file": "foo.py"}]]
    }
    
    config = DevbossConfig()
    result = search_codebase(config, Path("."), "foo")
    assert "foo.py" in result
    assert "def foo(): pass" in result

@patch("devboss.tools.rag.chromadb.PersistentClient")
def test_search_codebase_empty_collection(mock_chroma):
    from devboss.tools.rag import search_codebase
    mock_client = MagicMock()
    mock_chroma.return_value = mock_client
    
    mock_collection = MagicMock()
    mock_client.get_collection.return_value = mock_collection
    mock_collection.count.return_value = 0
    
    config = DevbossConfig()
    result = search_codebase(config, Path("."), "foo")
    assert result == ""
