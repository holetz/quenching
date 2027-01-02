"""The generic patterns refuse the host of a Lakebase endpoint, and leave the words around one alone."""
import unittest

import _paths  # noqa: F401

from quenching.common.leak_patterns import scan_generic

# Put together here, so this file holds none of them.
CLOUD, AZURE = "data" + "bricks.com", "azure" + "databricks.net"


class LakebaseHost(unittest.TestCase):
    def test_refuses_the_host_of_each_cloud_and_of_the_pooler(self):
        for host in (f"ep-cool-darkness-123456.database.us-east-1.cloud.{CLOUD}",
                     f"ep-cool-darkness-123456-pooler.database.eastus2.{AZURE}",
                     f"ep-cool-darkness-123456.database.us-central1.gcp.{CLOUD}",
                     f"instance-1234abcd.database.cloud.{CLOUD}",
                     f"EP-Cool-123.{CLOUD}"):
            with self.subTest(host=host):
                self.assertEqual(["lakebase-endpoint-host"], scan_generic(f"host={host} port=5432"))

    def test_leaves_documentation_and_placeholders_alone(self):
        for text in (f"https://docs.{CLOUD}/aws/en/oltp/projects/authentication",
                     f"<endpoint-id>.database.<region>.cloud.{CLOUD}",
                     f"https://accounts.cloud.{CLOUD}/", "db.example.database.windows.net"):
            with self.subTest(text=text):
                self.assertEqual([], scan_generic(text))


if __name__ == "__main__":
    unittest.main()
