import os
from pathlib import Path
from typing import List

import chromadb
from devboss.config import DevbossConfig

def get_chroma_client(config: DevbossConfig, base_dir: Path):
    db_path = base_dir / ".devboss" / "chroma_db"
    db_path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(db_path))

def _chunk_file(file_path: Path, max_chars: int = 1500) -> List[str]:
    """Very simplistic chunking for prototype."""
    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception:
        return []
    
    chunks = []
    lines = content.split('\n')
    current_chunk = []
    current_length = 0
    
    for line in lines:
        if current_length + len(line) > max_chars and current_chunk:
            chunks.append('\n'.join(current_chunk))
            current_chunk = [line]
            current_length = len(line)
        else:
            current_chunk.append(line)
            current_length += len(line) + 1
            
    if current_chunk:
        chunks.append('\n'.join(current_chunk))
    return chunks

def index_repo(config: DevbossConfig, repo: Path):
    """Indexes the python files in the repository."""
    client = get_chroma_client(config, repo)
    collection = client.get_or_create_collection(name="repo_index")
    
    for py_file in repo.rglob("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts or ".git" in py_file.parts or "__pycache__" in py_file.parts:
            continue
        
        chunks = _chunk_file(py_file)
        if not chunks:
            continue
            
        ids = [f"{py_file.relative_to(repo)}:{i}" for i in range(len(chunks))]
        metadatas = [{"file": str(py_file.relative_to(repo))} for _ in chunks]
        
        collection.upsert(
            documents=chunks,
            metadatas=metadatas,
            ids=ids
        )

def search_codebase(config: DevbossConfig, repo: Path, query: str, n_results: int = 3) -> str:
    """Searches the indexed codebase for the query."""
    client = get_chroma_client(config, repo)
    try:
        collection = client.get_collection(name="repo_index")
    except Exception:
        return ""
        
    if collection.count() == 0:
        return ""

    results = collection.query(
        query_texts=[query],
        n_results=n_results
    )
    
    if not results['documents'] or not results['documents'][0]:
        return ""
        
    snippets = []
    for doc, meta in zip(results['documents'][0], results['metadatas'][0]):
        snippets.append(f"--- {meta['file']} ---\n{doc}")
        
    return "\n\n".join(snippets)
