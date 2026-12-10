"""Live check of the OpenBao trust path: AppRole login, then a listing of secret/metadata/hosts; prints counts only."""
import sys

from facetClient import labSettings
from facetClient.secretStore import SecretStore, workstationName

store = SecretStore(labSettings.services().openBao, workstationName)
hosts = store.list("hosts")
print(f"logged in as {store.appRoleTarget}; token lease valid; hosts listing has {len(hosts)} entries")
sys.exit(0 if hosts else 1)
