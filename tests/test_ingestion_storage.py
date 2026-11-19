import unittest

from fastapi.testclient import TestClient
from neareast_api.db.entities import KnowledgeChunkEntity, KnowledgeDocumentEntity
from sqlalchemy import select
from storage_support import createStorageApp

from neareast_data.service import IngestionService


class IngestionStorageTests(unittest.TestCase):
    def setUp(self):
        self.app = createStorageApp()
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.addCleanup(self.app.state.databaseEngine.dispose)

    def test_embedding_updates_only_changed_documents_and_validates_dimension(self):
        with self.app.state.sessionFactory() as session:
            pending = IngestionService.embedDocuments(session, "test-model")
            self.assertEqual(len(pending["pending"]), 20)
            result = IngestionService.embedDocuments(
                session, "test-model", lambda model, texts: [[0.1] * 1536 for text in texts]
            )
            self.assertEqual(result["embedded"], 20)
            self.assertEqual(IngestionService.embedDocuments(session, "test-model")["pending"], [])
            document = session.get(KnowledgeDocumentEntity, "station_mukho")
            document.body += " 변경됨"
            session.commit()
            self.assertEqual(
                IngestionService.embedDocuments(session, "test-model")["pending"], ["station_mukho"]
            )
            with self.assertRaises(ValueError):
                IngestionService.embedDocuments(
                    session, "test-model", lambda model, texts: [[0.1] * 3 for text in texts]
                )
            self.assertEqual(
                session.scalar(select(KnowledgeChunkEntity)).embeddingModel, "test-model"
            )
