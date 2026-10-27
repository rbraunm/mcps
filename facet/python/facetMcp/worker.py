"""facet's tools as a worker process of the front (facetMcp), which starts it with python -m facetMcp.worker."""
from facetMcp.server import server

server.run()
