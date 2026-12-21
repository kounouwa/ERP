-- Run after migrations, using an authorized MySQL DBA account.
-- These guards supplement the application checks. Do not enable global trust
-- or grant DBA privileges to the application account to install them.
CREATE TRIGGER IF NOT EXISTS erp_financial_version_no_update
BEFORE UPDATE ON operations_financialversion
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Financial version is read-only';

CREATE TRIGGER IF NOT EXISTS erp_financial_version_no_delete
BEFORE DELETE ON operations_financialversion
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Financial version is read-only';
