-- Install after 0013 with an authorized MySQL DBA account.
CREATE TRIGGER IF NOT EXISTS erp_forecast_no_update
BEFORE UPDATE ON operations_completionforecast
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Completion forecast is read-only';

CREATE TRIGGER IF NOT EXISTS erp_forecast_no_delete
BEFORE DELETE ON operations_completionforecast
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Completion forecast is read-only';
