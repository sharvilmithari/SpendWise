-- Apply in the Supabase SQL Editor before enabling cloud accounts.
BEGIN;

CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    username TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.transactions (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('Income', 'Expense')),
    amount NUMERIC(15, 2) NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    date DATE NOT NULL,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS public.settings (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    monthly_budget NUMERIC(15, 2) NOT NULL DEFAULT 0,
    daily_limit NUMERIC(15, 2) NOT NULL DEFAULT 0
);

-- 1. SMART GOALS TABLE
CREATE TABLE IF NOT EXISTS goals (
    id SERIAL PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    target_amount NUMERIC(15, 2) NOT NULL,
    current_amount NUMERIC(15, 2) DEFAULT 0.00,
    target_date DATE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 2. SPLIT BILLS GROUPS
CREATE TABLE IF NOT EXISTS split_groups (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    created_by UUID REFERENCES auth.users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 3. SPLIT BILLS GROUP MEMBERS
CREATE TABLE IF NOT EXISTS split_group_members (
    id SERIAL PRIMARY KEY,
    group_id INT REFERENCES split_groups(id) ON DELETE CASCADE,
    friend_name TEXT NOT NULL,
    user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT unique_group_friend UNIQUE (group_id, friend_name)
);

-- 4. SPLIT BILLS
CREATE TABLE IF NOT EXISTS split_bills (
    id SERIAL PRIMARY KEY,
    group_id INT REFERENCES split_groups(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    amount NUMERIC(15, 2) NOT NULL,
    paid_by_name TEXT NOT NULL, -- Friend name or username of the person who paid
    paid_by_uid UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    date DATE NOT NULL,
    split_type TEXT DEFAULT 'equal',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 5. SPLIT BILL SHARES (who owes how much for a bill)
CREATE TABLE IF NOT EXISTS split_bill_shares (
    id SERIAL PRIMARY KEY,
    bill_id INT REFERENCES split_bills(id) ON DELETE CASCADE,
    member_name TEXT NOT NULL,
    share_amount NUMERIC(15, 2) NOT NULL,
    has_settled BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT unique_bill_member UNIQUE (bill_id, member_name)
);

-- 6. SPLIT SETTLEMENTS (payment logs between friends)
CREATE TABLE IF NOT EXISTS split_settlements (
    id SERIAL PRIMARY KEY,
    group_id INT REFERENCES split_groups(id) ON DELETE CASCADE,
    from_member TEXT NOT NULL,
    to_member TEXT NOT NULL,
    amount NUMERIC(15, 2) NOT NULL,
    date DATE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- A linked account can use its groups. A free-text friend name is a ledger label.
CREATE SCHEMA IF NOT EXISTS spendwise_private;
REVOKE ALL ON SCHEMA spendwise_private FROM PUBLIC;
GRANT USAGE ON SCHEMA spendwise_private TO authenticated;
CREATE OR REPLACE FUNCTION spendwise_private.can_access_group(gid integer)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT EXISTS (SELECT FROM public.split_groups WHERE id = gid AND created_by = auth.uid())
        OR EXISTS (SELECT FROM public.split_group_members WHERE group_id = gid AND user_id = auth.uid());
$$;
REVOKE ALL ON FUNCTION spendwise_private.can_access_group(integer) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION spendwise_private.can_access_group(integer) TO authenticated;

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_owner ON public.profiles;
CREATE POLICY spendwise_owner ON public.profiles FOR ALL TO authenticated
    USING (id = auth.uid()) WITH CHECK (id = auth.uid());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles TO authenticated;

ALTER TABLE public.transactions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_owner ON public.transactions;
CREATE POLICY spendwise_owner ON public.transactions FOR ALL TO authenticated
    USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.transactions TO authenticated;

ALTER TABLE public.settings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_owner ON public.settings;
CREATE POLICY spendwise_owner ON public.settings FOR ALL TO authenticated
    USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.settings TO authenticated;

ALTER TABLE public.goals ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_owner ON public.goals;
CREATE POLICY spendwise_owner ON public.goals FOR ALL TO authenticated
    USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
GRANT SELECT, INSERT, UPDATE, DELETE ON public.goals TO authenticated;

ALTER TABLE public.split_groups ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_group_read ON public.split_groups;
CREATE POLICY spendwise_group_read ON public.split_groups FOR SELECT TO authenticated USING (spendwise_private.can_access_group(id) OR created_by = auth.uid());
DROP POLICY IF EXISTS spendwise_group_insert ON public.split_groups;
CREATE POLICY spendwise_group_insert ON public.split_groups FOR INSERT TO authenticated WITH CHECK (created_by = auth.uid());
GRANT SELECT, INSERT ON public.split_groups TO authenticated;

ALTER TABLE public.split_group_members ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_group_read ON public.split_group_members;
CREATE POLICY spendwise_group_read ON public.split_group_members FOR SELECT TO authenticated USING (spendwise_private.can_access_group(group_id));
DROP POLICY IF EXISTS spendwise_group_insert ON public.split_group_members;
CREATE POLICY spendwise_group_insert ON public.split_group_members FOR INSERT TO authenticated WITH CHECK (EXISTS (SELECT FROM public.split_groups g WHERE g.id = group_id AND g.created_by = auth.uid()));
GRANT SELECT, INSERT ON public.split_group_members TO authenticated;

ALTER TABLE public.split_bills ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_group_read ON public.split_bills;
CREATE POLICY spendwise_group_read ON public.split_bills FOR SELECT TO authenticated USING (spendwise_private.can_access_group(group_id));
DROP POLICY IF EXISTS spendwise_group_insert ON public.split_bills;
CREATE POLICY spendwise_group_insert ON public.split_bills FOR INSERT TO authenticated WITH CHECK (spendwise_private.can_access_group(group_id));
GRANT SELECT, INSERT ON public.split_bills TO authenticated;

ALTER TABLE public.split_bill_shares ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_group_read ON public.split_bill_shares;
CREATE POLICY spendwise_group_read ON public.split_bill_shares FOR SELECT TO authenticated USING (EXISTS (SELECT FROM public.split_bills b WHERE b.id = bill_id));
DROP POLICY IF EXISTS spendwise_group_insert ON public.split_bill_shares;
CREATE POLICY spendwise_group_insert ON public.split_bill_shares FOR INSERT TO authenticated WITH CHECK (EXISTS (SELECT FROM public.split_bills b WHERE b.id = bill_id));
GRANT SELECT, INSERT ON public.split_bill_shares TO authenticated;

ALTER TABLE public.split_settlements ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spendwise_group_read ON public.split_settlements;
CREATE POLICY spendwise_group_read ON public.split_settlements FOR SELECT TO authenticated USING (spendwise_private.can_access_group(group_id));
DROP POLICY IF EXISTS spendwise_group_insert ON public.split_settlements;
CREATE POLICY spendwise_group_insert ON public.split_settlements FOR INSERT TO authenticated WITH CHECK (spendwise_private.can_access_group(group_id));
GRANT SELECT, INSERT ON public.split_settlements TO authenticated;

DROP POLICY IF EXISTS spendwise_group_delete ON public.split_groups;
CREATE POLICY spendwise_group_delete ON public.split_groups FOR DELETE TO authenticated USING (created_by = auth.uid());
GRANT DELETE ON public.split_groups TO authenticated;

-- Support schemas using SERIAL or an identity column, including existing installations.
DO $$
DECLARE
    tbl text;
    seq_name text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['transactions','goals','split_groups','split_group_members',
                               'split_bills','split_bill_shares','split_settlements']
    LOOP
        seq_name := pg_get_serial_sequence('public.' || tbl, 'id');
        IF seq_name IS NOT NULL THEN
            EXECUTE format('GRANT USAGE ON SEQUENCE %s TO authenticated', seq_name::regclass);
        END IF;
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.create_spendwise_group(group_name text, creator_name text, members text[])
RETURNS integer LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE gid integer;
BEGIN
    INSERT INTO public.split_groups (name, created_by) VALUES (group_name, auth.uid()) RETURNING id INTO gid;
    INSERT INTO public.split_group_members (group_id, friend_name, user_id)
        SELECT gid, member, CASE WHEN member = creator_name THEN auth.uid() END FROM unnest(members) AS member;
    RETURN gid;
END;
$$;

CREATE OR REPLACE FUNCTION public.add_spendwise_bill(gid integer, description_text text, bill_amount numeric,
    payer text, payer_uid uuid, bill_date date, shares jsonb)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE bid integer;
BEGIN
    INSERT INTO public.split_bills (group_id, description, amount, paid_by_name, paid_by_uid, date)
        VALUES (gid, description_text, bill_amount, payer, payer_uid, bill_date) RETURNING id INTO bid;
    INSERT INTO public.split_bill_shares (bill_id, member_name, share_amount)
        SELECT bid, key, value::numeric FROM jsonb_each_text(shares);
END;
$$;

CREATE OR REPLACE FUNCTION public.reset_spendwise_data()
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
    DELETE FROM public.transactions WHERE user_id = auth.uid();
    DELETE FROM public.goals WHERE user_id = auth.uid();
    DELETE FROM public.settings WHERE user_id = auth.uid();
    DELETE FROM public.split_groups WHERE created_by = auth.uid();
END;
$$;

COMMIT;
