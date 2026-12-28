-- ITER-005 Step 1 document soft-delete approval writer grants.

GRANT UPDATE ON TABLE document TO rag_approval_writer;
GRANT INSERT ON TABLE document_lifecycle_event TO rag_approval_writer;
