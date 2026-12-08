-- ==============================================================================
-- SMART FARMING: SUPABASE AUTHENTICATION INTEGRATION TRIGGER (HARDENED)
-- ==============================================================================
-- 1. Ensure password_hash in public.users is nullable (since Supabase manages auth.users)
ALTER TABLE public.users ALTER COLUMN password_hash DROP NOT NULL;

-- 2. Define trigger function to sync auth.users into public.users and provision public.farms
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
  v_role text;
  v_name text;
  v_language text;
  v_farm_name text;
  v_location text;
BEGIN
  -- Security guard: Read role strictly from server-controlled raw_app_meta_data.
  -- Client-controlled raw_user_meta_data can NEVER set role to expert or admin.
  v_role := coalesce(new.raw_app_meta_data->>'role', 'farmer');
  IF v_role NOT IN ('farmer', 'expert', 'admin') THEN
    v_role := 'farmer';
  END IF;

  v_name := coalesce(new.raw_user_meta_data->>'name', split_part(new.email, '@', 1));
  v_language := coalesce(new.raw_user_meta_data->>'language', 'English');
  v_location := coalesce(new.raw_user_meta_data->>'location', 'Gujarat, India');
  v_farm_name := coalesce(new.raw_user_meta_data->>'farm_name', (v_name || '''s Farm'));

  -- Insert public.users. Do NOT overwrite existing user role on conflict.
  INSERT INTO public.users (
    id,
    email,
    phone,
    name,
    language,
    role,
    created_at
  )
  VALUES (
    new.id::text,
    new.email,
    new.phone,
    v_name,
    v_language,
    v_role,
    coalesce(new.created_at, now())
  )
  ON CONFLICT (id) DO UPDATE SET
    email = excluded.email,
    phone = coalesce(excluded.phone, public.users.phone),
    name = coalesce(excluded.name, public.users.name);

  -- If user role is farmer, automatically create their initial Farm record if not present
  IF v_role = 'farmer' THEN
    INSERT INTO public.farms (
      user_id,
      name,
      location,
      area_acres,
      latitude,
      longitude,
      crop_history
    )
    VALUES (
      new.id::text,
      v_farm_name,
      v_location,
      nullif(new.raw_user_meta_data->>'farm_area_acres', '')::double precision,
      nullif(new.raw_user_meta_data->>'latitude', '')::double precision,
      nullif(new.raw_user_meta_data->>'longitude', '')::double precision,
      '[]'::json
    )
    ON CONFLICT (user_id) DO NOTHING;
  END IF;

  RETURN new;
END;
$$;

-- 3. Install the trigger on auth.users (AFTER INSERT only)
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
  AFTER INSERT ON auth.users
  FOR EACH ROW EXECUTE PROCEDURE public.handle_new_user();

-- 4. Enable Row Level Security (RLS) on every table in public schema.
-- Client Data API roles (anon, authenticated) have no permissive policies and are denied by default;
-- the FastAPI backend (postgres / service_role) bypasses RLS and handles authorization explicitly.
DO $$
DECLARE
  r record;
BEGIN
  FOR r IN
    SELECT tablename
    FROM pg_tables
    WHERE schemaname = 'public'
  LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', r.tablename);
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
      EXECUTE format('DROP POLICY IF EXISTS "service_role_full_access" ON public.%I', r.tablename);
      EXECUTE format(
        'CREATE POLICY "service_role_full_access" ON public.%I FOR ALL TO service_role USING (true) WITH CHECK (true)',
        r.tablename
      );
    END IF;
  END LOOP;
END;
$$;
