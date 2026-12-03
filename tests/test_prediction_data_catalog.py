"""Future input contracts are readable without a profile and never import data."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console.storage import Store


class PredictionDataCatalogTests(unittest.TestCase):
    def test_authenticated_read_only_catalog_needs_no_operating_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, CECEP_DB_PATH=str(Path(folder)/"db.sqlite3"),
                            CECEP_AUTH_REQUIRED="1", CECEP_KNOWLEDGE_ACCESS_JSON="",
                            CECEP_ML_WORKER="0", CECEP_AGENT_WORKER="0"):
                with Store() as store:
                    store.initialize()
                    with TestClient(create_app()) as client:
                        url="/api/v1/operations/prediction-data-catalog"
                        self.assertEqual(client.get(url).status_code, 401)
                        body=dict(username="input_contract_test",display_name="隔离测试",
                                  password="OnlyInTest!025138",confirm_password="OnlyInTest!025138")
                        self.assertEqual(client.post("/api/v1/auth/register",json=body).status_code,200)
                        before={t:store.db.execute("SELECT count(*) FROM "+t).fetchone()[0]
                                for t in ("op_record","ml_object","data_source","station_actual","weather_forecast")}
                        response=client.get(url)
                        self.assertEqual(response.status_code,200,response.text)
                        result=response.json()
                        self.assertEqual({item["key"] for item in result["items"]},
                                         {"weather_forecast","weather_observation","station_power",
                                          "operation_event","station_parameters"})
                        for item in result["items"]:
                            self.assertFalse(item["can_import"])
                            self.assertEqual(item["participation"]["state"],"not_connected")
                            self.assertEqual(item["validation"]["state"],"not_started")
                            self.assertTrue(item["fields"] and item["processing"] and item["purpose"])
                        self.assertEqual(before,{t:store.db.execute("SELECT count(*) FROM "+t).fetchone()[0]
                                                 for t in before})
                        self.assertEqual(client.post(url,json={"source":"invented"}).status_code,405)
                        again=client.get(url).json()
                        self.assertEqual(result,again)

    def test_required_time_boundaries_and_units_are_present_in_guides(self):
        from cecep_console.prediction_data_catalog import catalog
        data=catalog()
        names={f["name"] for f in data["common_fields"]}
        self.assertIn("源发布时间",names)
        self.assertIn("接收时间",names)
        weather=data["items"][0]
        self.assertTrue(any("积算窗口" in f["meaning"] for f in weather["fields"]))
        # Callers cannot mutate the registry by retaining a previous response.
        weather["fields"].clear()
        self.assertTrue(catalog()["items"][0]["fields"])
