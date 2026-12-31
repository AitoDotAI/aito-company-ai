# the change log line

('connector', 'op@example.com', 'approved', 'connector approved by op@example.com: https://claude.ai/api/mcp/auth_callback')

# the operator lists and ends connections

connected: {'connectors': [{'email': 'op@example.com', 'address': 'https://claude.ai/api/mcp/auth_callback', 'connections': 1}]}
/mcp                -> 200
list, end, by a guest -> [403, 403]
end                 -> 200 {'disconnected': 1}
/mcp afterwards     -> 401
connected: {'connectors': []}
