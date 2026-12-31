# async routes

on the event loop: ['connectors_disconnect', 'connectors_list', 'health']
take no turn: ['assistant_chat', 'documents_classify', 'documents_context', 'pwin_batch_route', 'routines_prepare', 'todos_classify']
take turns: 30
plain routes that write, without a turn: ['routines_run', 'search_reindex']

# remote MCP tools

on the event loop: []; wrapped twice: []
take turns: ['add_channel', 'add_contact', 'add_deal', 'add_document', 'add_event', 'add_experiment', 'add_fact', 'add_material', 'add_post', 'add_todo', 'archive_todo', 'assign', 'claim_todo', 'complete_todo', 'decide_event', 'log_deal_update', 'log_decision', 'log_experiment_result', 'log_post_result', 'log_session', 'log_touch', 'mark_item', 'record_click', 'set_post_link_path', 'supersede_fact', 'tick_routine', 'update_document', 'update_todo', 'upsert_tech_node']
listed as reading, but not a tool: []
