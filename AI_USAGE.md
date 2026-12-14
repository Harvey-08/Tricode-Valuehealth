# AI Usage Log

## Tools & Agents Used
- **Antigravity / AI Coding Agent**: Used for scaffolding Person 2's schemas, extractor, Hybrid RAG retriever, FastAPI endpoints, and unit tests.

## 3 Places Where the AI Agent Was Wrong (and How We Caught It)
<!-- Fill in 3 real examples you catch while reviewing/debugging during the hackathon -->
1. **Test runner dependency assumption**: The agent initially wrote `pytest`-only assertions and ran `python -m pytest`, which failed because `pytest` was not installed in the local Python environment. Caught by running the suite and refactoring `tests/test_pipeline.py` to `unittest.TestCase` (compatible with both `unittest` and `pytest`).
2. **Placeholder #2**: *(Log a real bug/hallucination you catch during Person 1 integration or kickoff rule updates.)*
3. **Placeholder #3**: *(Log a real bug/hallucination you catch during dev-set error analysis.)*
