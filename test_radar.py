from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request

import radar


class FiltroTest(unittest.TestCase):
    def setUp(self):
        fixture = radar.ROOT / "demo" / "vagas-exemplo.json"
        self.payload = json.loads(fixture.read_text(encoding="utf-8"))

    def test_demonstracao_aplica_os_dois_filtros_e_ordena_por_data(self):
        jobs = radar.parse_jobs(self.payload)
        selected = radar.filter_jobs(jobs, radar.DEFAULT_KEYWORDS)
        self.assertEqual([job.id for job in selected], [11002, 11001])

    def test_localizacoes_reconhecidas_e_restricoes(self):
        for allowed in ("Worldwide", "LATAM, Europe", "Brasil", "América Latina", "Brazil only"):
            with self.subTest(location=allowed):
                self.assertTrue(radar.location_allows_brazil(allowed))
        for restricted in ("USA only", "Worldwide except Brazil", "Europe / USA", ""):
            with self.subTest(location=restricted):
                self.assertFalse(radar.location_allows_brazil(restricted))

    def test_dados_malformados_duplicatas_e_links_externos(self):
        first_job = self.payload["jobs"][0]
        self.payload["jobs"] += [first_job, None, {**first_job, "id": 12000, "url": "https://example.com/x"}]
        self.assertEqual(len(radar.parse_jobs(self.payload)), 4)
        with self.assertRaises(radar.RadarError):
            radar.parse_jobs({"jobs": None})


class PublicacaoTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / "sent.sqlite"
        self.endpoint = radar.webhook_endpoint("https://discord.com/api/webhooks/123/token-de-teste")
        self.jobs = [
            radar.Job(10, "Network Analyst", "Exemplo", "Worldwide",
                      "https://remotive.com/remote-jobs/exemplo/10", "2026-12-01T12:00:00"),
            radar.Job(11, "IT Support", "Exemplo", "Brazil",
                      "https://remotive.com/remote-jobs/exemplo/11", "2026-12-01T12:00:00"),
        ]

    def test_envia_so_o_limite_e_nao_repete_na_proxima_execucao(self):
        with patch.object(radar, "send_to_discord", return_value="id") as send:
            self.assertEqual(radar.publish(self.jobs, self.state, self.endpoint, 1), 1)
            self.assertEqual(radar.publish(self.jobs, self.state, self.endpoint, 1), 1)
            self.assertEqual(radar.publish(self.jobs, self.state, self.endpoint, 1), 0)
        self.assertEqual([call.args[1] for call in send.call_args_list], [[self.jobs[0]], [self.jobs[1]]])

    def test_falha_no_discord_preserva_vagas_para_a_proxima_execucao(self):
        with patch.object(radar, "send_to_discord", side_effect=radar.RadarError("timeout")):
            with self.assertRaises(radar.RadarError):
                radar.publish(self.jobs, self.state, self.endpoint, 2)
        with closing(sqlite3.connect(self.state)) as database:
            self.assertEqual(database.execute("SELECT count(*) FROM sent_jobs").fetchone(), (0,))
        with patch.object(radar, "send_to_discord", return_value="id"):
            self.assertEqual(radar.publish(self.jobs, self.state, self.endpoint, 2), 2)

    def test_http_de_erro_nao_expoe_o_token(self):
        request = Request(self.endpoint, data=b"{}", method="POST")
        failure = HTTPError(self.endpoint, 401, "Unauthorized", None, None)
        with patch.object(radar, "urlopen", side_effect=failure) as open_url:
            with self.assertRaisesRegex(radar.RadarError, r"^Discord: HTTP 401\.$"):
                radar.request_json(request, "Discord")
            open_url.assert_called_once()

    def test_confirmacao_do_discord_e_obrigatoria(self):
        with patch.object(radar, "request_json", return_value={}):
            with self.assertRaises(radar.RadarError):
                radar.send_to_discord(self.endpoint, self.jobs)

    def test_erro_temporario_na_coleta_permite_tentar_de_novo(self):
        failed = HTTPError(radar.REMOTIVE_URL, 503, "Unavailable", None, None)
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"jobs": []}'
        with patch.object(radar, "urlopen", side_effect=[failed, response]) as open_url:
            with patch.object(radar.time, "sleep"):
                self.assertEqual(radar.fetch_jobs(), {"jobs": []})
        self.assertEqual(open_url.call_count, 2)


if __name__ == "__main__":
    unittest.main()
