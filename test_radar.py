import contextlib
import io
import os
import urllib.error
import unittest
from unittest.mock import patch

import radar


class OfficialCompanySourceTests(unittest.TestCase):
    def test_commvault_greenhouse_source_is_loaded(self):
        jobs = [{"id": "commvault-1"}]

        with patch.object(
                radar, "fetch_greenhouse_jobs", return_value=jobs) as fetch:
            result = radar.fetch_official_company_jobs()

        fetch.assert_called_once_with(
            "https://boards-api.greenhouse.io/v1/boards/commvault/jobs?content=true",
            "Commvault",
        )
        self.assertEqual(result, jobs)


class MainConfigurationTests(unittest.TestCase):
    def test_missing_secrets_skip_radar_before_fetching_listings(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(radar, "fetch_json") as fetch_json, \
                contextlib.redirect_stdout(output):
            radar.main()

        fetch_json.assert_not_called()
        self.assertIn("Missing required configuration:", output.getvalue())
        self.assertIn("SHEETS_WEBHOOK_URL", output.getvalue())
        self.assertIn("Skipping job radar.", output.getvalue())


class SheetsWebhookTests(unittest.TestCase):
    def test_forbidden_webhook_does_not_abort_radar(self):
        listing = {
            "company_name": "Druva",
            "title": "Cloud Engineer",
            "url": "https://example.com/job",
        }
        output = io.StringIO()
        forbidden = urllib.error.HTTPError(
            "https://example.com/webhook", 403, "Forbidden", None, None
        )

        with patch.dict(os.environ, {
            "SHEETS_WEBHOOK_URL": "https://example.com/webhook",
            "SHEETS_WEBHOOK_KEY": "test-key",
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
        }), patch.object(radar, "fetch_json", return_value=[listing]), \
                patch.object(radar.urllib.request, "urlopen",
                             side_effect=forbidden), \
                patch.object(radar, "send_telegram") as send_telegram, \
                contextlib.redirect_stdout(output):
            radar.main()

        send_telegram.assert_not_called()
        self.assertIn("HTTP 403", output.getvalue())
        self.assertIn("allows access to anyone", output.getvalue())
        self.assertIn("Finished.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
