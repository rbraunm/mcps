"""Live check of the OpenBao trust path: AppRole login, then a listing of secret/metadata/hosts; prints counts only."""
import sys

from facetClient.secretStore import SecretStore, addressSetting, requireSetting, workstationSetting

store = SecretStore(requireSetting(addressSetting), requireSetting(workstationSetting))
hosts = store.list("hosts")
print(f"logged in as {store.appRoleTarget}; token lease valid; hosts listing has {len(hosts)} entries")
sys.exit(0 if hosts else 1)
