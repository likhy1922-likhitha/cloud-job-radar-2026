import contextlib
import io
import os
import unittest
from unittest.mock import patch

import radar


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


if __name__ == "__main__":
    unittest.main()
