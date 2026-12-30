a traceback: exit 1, ConnectionError, NameResolutionError
an answer over several lines: exit 1, LLMError, HTTP 400
our own message: exit 1, ConnectionError
keys and customer data: exit 1, AitoError, HTTP 413
a carriage return and a tab: exit 1, ValueError
no error named: exit 1
nothing: exit 1
