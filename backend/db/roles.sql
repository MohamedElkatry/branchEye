DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'brancheye_owner') THEN
    CREATE ROLE brancheye_owner LOGIN PASSWORD 'brancheye_owner_dev';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'brancheye_app') THEN
    CREATE ROLE brancheye_app LOGIN NOBYPASSRLS PASSWORD 'brancheye_app_dev';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'brancheye_admin') THEN
    CREATE ROLE brancheye_admin LOGIN BYPASSRLS PASSWORD 'brancheye_admin_dev';
  END IF;
END
$$;
