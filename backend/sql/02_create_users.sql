-- Two MySQL users on the shared RDS instance. Run as an admin user.
-- Replace the passwords below and mirror them into the backend .env file.

-- 1) Application read/write user: owns the app_* tables, but cannot touch metavideos.
CREATE USER IF NOT EXISTS 'app_rw'@'%' IDENTIFIED BY 'CHANGE_ME_APP';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES
    ON `clair-meta-db`.`app_users` TO 'app_rw'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES
    ON `clair-meta-db`.`app_projects` TO 'app_rw'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES
    ON `clair-meta-db`.`app_project_members` TO 'app_rw'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES
    ON `clair-meta-db`.`app_chats` TO 'app_rw'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES
    ON `clair-meta-db`.`app_messages` TO 'app_rw'@'%';
-- For the very first boot, the app needs CREATE to make the app_* tables.
-- If tables are pre-created, you may drop the CREATE/ALTER grants afterwards.

-- 2) Analytics read-only user: can ONLY read the normalized view. This is the user
--    the LLM-generated SQL runs as, so it must never see app_* tables or base tables.
CREATE USER IF NOT EXISTS 'analytics_ro'@'%' IDENTIFIED BY 'CHANGE_ME_ANALYTICS';
GRANT SELECT ON `clair-meta-db`.`v_metavideos` TO 'analytics_ro'@'%';
-- Curated attribute-extraction views (see 04_attribute_views.sql). Safe to expose:
-- vetted columns only, never the raw app_* tables.
GRANT SELECT ON `clair-meta-db`.`v_video_entities` TO 'analytics_ro'@'%';
GRANT SELECT ON `clair-meta-db`.`v_video_extractions` TO 'analytics_ro'@'%';

FLUSH PRIVILEGES;
