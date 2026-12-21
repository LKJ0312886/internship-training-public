from tools import ragflow_client


class FakeResponse:
    def json(self):
        return {
            "data": {
                "chunks": [{
                    "content": "financial evidence",
                    "document_keyword": "annual-report.pdf",
                    "similarity": 0.81,
                }]
            }
        }


def test_ragflow_v026_source_field(monkeypatch):
    monkeypatch.setattr(ragflow_client.httpx, "post", lambda *args, **kwargs: FakeResponse())
    monkeypatch.setattr(ragflow_client, "DEFAULT_KB", "dataset-id")
    result = ragflow_client.retrieve("question")
    assert result["empty"] is False
    assert result["chunks"] == [{
        "content": "financial evidence",
        "source": "annual-report.pdf",
        "score": 0.81,
    }]
