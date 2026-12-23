# API

  GET /api/engagements?weeks=0 -> 400 {'error': 'weeks must be ≥ 1'}
  GET /api/engagements?weeks=-2 -> 400 {'error': 'weeks must be ≥ 1'}
  GET /api/engagements?weeks=1 -> 200

# MCP

  engagement_kpis(weeks=0): Error executing tool engagement_kpis: weeks must be at least 1, got 0
