# the remote tool surface (read + safe writes)

80 tools exposed over HTTP:
  account_sheet
  add_channel
  add_contact
  add_deal
  add_document
  add_event
  add_experiment
  add_fact
  add_material
  add_post
  add_todo
  archive_todo
  assign
  briefing
  claim_todo
  classify_todo
  company_detail
  company_list
  complete_todo
  deal_pipeline
  decide_event
  decision_scorecard
  document_diary
  document_read
  document_topics
  documents_list
  engagement_kpis
  experiment_board
  fact_ledger
  find_todos
  flow_board
  funnel
  graph_questions
  graph_search
  harvest_queue
  list_channels
  list_facts
  list_materials
  list_posts
  list_users
  log_deal_update
  log_decision
  log_experiment_result
  log_post_result
  log_session
  log_touch
  mark_item
  my_work
  opener_context
  overdue_commitments
  predict
  prepare_routine
  recent_changes
  record_click
  relate
  routines_board
  run_routine
  score_post
  search
  segment_360
  set_post_link_path
  supersede_fact
  tech_tree
  tick_routine
  todo_read
  todos_area
  todos_now
  unanswered_accounts
  update_document
  update_todo
  upsert_tech_node
  waiting_list
  web_digest
  web_kpis
  web_paths
  web_paths_to
  web_traffic
  what_changed
  who_to_call
  who_to_reach

# destructive tools are NOT on the remote surface (stay on local stdio)

  confirm_fact: exposed=False
  create_backup: exposed=False
  forget_web_visitor: exposed=False
  reindex_search: exposed=False
  remove_document: exposed=False
