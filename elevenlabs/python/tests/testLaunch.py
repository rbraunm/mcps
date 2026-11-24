import tempfile
import unittest

from elevenLabsMcp.launch import LaunchError, upstreamEnvironment


def secretWith(fields):
  def read(path):
    if path != "services/elevenlabs/api":
      raise AssertionError(f"read the wrong secret: {path}")
    return fields
  return read


class UpstreamEnvironmentTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.mkdtemp()

  def testTheKeyComesFromOpenBaoAndTheFilesGoToTheMachinesFolder(self):
    settings = upstreamEnvironment({"elevenLabsOutputFolder": self.folder}, secretWith({"apiKey": "k-123"}))
    self.assertEqual(settings, {"ELEVENLABS_API_KEY": "k-123", "ELEVENLABS_MCP_BASE_PATH": self.folder,
      "ELEVENLABS_MCP_OUTPUT_MODE": "files"})

  def testAMissingOrAbsentFolderStopsTheStartNamingTheVariable(self):
    with self.assertRaisesRegex(LaunchError, "elevenLabsOutputFolder must name an existing folder.*None"):
      upstreamEnvironment({}, secretWith({"apiKey": "k"}))
    with self.assertRaisesRegex(LaunchError, "elevenLabsOutputFolder must name an existing folder.*nowhere"):
      upstreamEnvironment({"elevenLabsOutputFolder": self.folder + "/nowhere"}, secretWith({"apiKey": "k"}))

  def testAKeyOrFolderSetByHandIsRefusedSoTheKeyIsNeverInConfiguration(self):
    with self.assertRaisesRegex(LaunchError, "ELEVENLABS_API_KEY, ELEVENLABS_MCP_BASE_PATH must not be set"):
      upstreamEnvironment({"elevenLabsOutputFolder": self.folder, "ELEVENLABS_API_KEY": "k",
        "ELEVENLABS_MCP_BASE_PATH": self.folder}, secretWith({"apiKey": "k"}))

  def testASecretWithoutItsKeyStopsTheStart(self):
    with self.assertRaisesRegex(LaunchError, "the OpenBao secret services/elevenlabs/api has no apiKey"):
      upstreamEnvironment({"elevenLabsOutputFolder": self.folder}, secretWith({"apiKey": ""}))


if __name__ == "__main__":
  unittest.main()
