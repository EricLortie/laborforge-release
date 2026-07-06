--
-- PostgreSQL database dump
--

\restrict QIqZp7ev10Yzs0WI0twj9DfohMu3yEdhfwD4CiuDEiSnNAuC58QnbZ9ufSjatpz

-- Dumped from database version 15.14 (Debian 15.14-1.pgdg12+1)
-- Dumped by pg_dump version 15.14 (Debian 15.14-1.pgdg12+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


SET default_table_access_method = heap;

--
-- Name: a2a_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.a2a_tasks (
    id integer NOT NULL,
    task_id character varying(64) NOT NULL,
    context_id character varying(64),
    conversation_id integer,
    agent_id integer,
    ecosystem_id integer,
    caller_instance_id character varying(64),
    caller_agent_id character varying(255),
    caller_ip character varying(45),
    status character varying(20) DEFAULT 'submitted'::character varying NOT NULL,
    status_message text,
    skill_id character varying(255),
    input_modes jsonb,
    output_modes jsonb,
    message_count integer DEFAULT 0,
    last_message_id character varying(64),
    artifacts jsonb,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone,
    completed_at timestamp with time zone,
    task_metadata jsonb DEFAULT '{}'::jsonb,
    push_notification_url character varying(2048),
    push_notification_token character varying(512)
);


--
-- Name: a2a_tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.a2a_tasks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: a2a_tasks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.a2a_tasks_id_seq OWNED BY public.a2a_tasks.id;


--
-- Name: action_cost_assessments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.action_cost_assessments (
    id bigint NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    conversation_id integer,
    action_type character varying(50) NOT NULL,
    action_details json,
    self_assessed_cost integer NOT NULL,
    assessment_reasoning text,
    assessment_breakdown json,
    assessment_status character varying(20) NOT NULL,
    cost_reserved integer,
    validation_enabled boolean NOT NULL,
    validator_agent_id integer,
    validated_cost integer,
    validation_reasoning text,
    validation_adjustment integer,
    final_cost integer NOT NULL,
    points_deducted integer NOT NULL,
    action_duration_ms integer,
    action_success boolean NOT NULL,
    action_error text,
    flagged_as_suspicious boolean NOT NULL,
    flagged_reason text,
    human_reviewed boolean NOT NULL,
    human_adjustment integer,
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: action_cost_assessments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.action_cost_assessments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: action_cost_assessments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.action_cost_assessments_id_seq OWNED BY public.action_cost_assessments.id;


--
-- Name: adp_cache; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.adp_cache (
    id integer NOT NULL,
    ecosystem_slug character varying,
    agent_data jsonb NOT NULL,
    total_agents integer NOT NULL,
    generated_at timestamp without time zone NOT NULL,
    version character varying NOT NULL,
    cache_metadata jsonb
);


--
-- Name: adp_cache_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.adp_cache_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: adp_cache_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.adp_cache_id_seq OWNED BY public.adp_cache.id;


--
-- Name: agent_analytics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_analytics (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer,
    date date NOT NULL,
    time_period character varying NOT NULL,
    conversation_count integer NOT NULL,
    message_count integer NOT NULL,
    total_tokens integer NOT NULL,
    total_cost double precision NOT NULL,
    avg_response_time double precision,
    error_rate double precision NOT NULL,
    success_rate double precision NOT NULL,
    tools_used json,
    models_used json,
    new_conversations integer NOT NULL,
    new_messages integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_analytics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_analytics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_analytics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_analytics_id_seq OWNED BY public.agent_analytics.id;


--
-- Name: agent_avatars; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_avatars (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    avatar_type character varying(20) DEFAULT 'sprite'::character varying NOT NULL,
    model_url text,
    model_version character varying(20),
    thumbnail_url text,
    preview_url text,
    generation_provider character varying(50),
    generation_prompt text,
    generation_config jsonb,
    generation_cost numeric(10,4),
    design_type character varying(50) DEFAULT 'custom'::character varying NOT NULL,
    designed_by_agent boolean DEFAULT false NOT NULL,
    design_iteration integer DEFAULT 1 NOT NULL,
    parent_avatar_id integer,
    avatar_config jsonb DEFAULT '{}'::jsonb NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    processing_status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    processing_error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer
);


--
-- Name: agent_avatars_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_avatars_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_avatars_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_avatars_id_seq OWNED BY public.agent_avatars.id;


--
-- Name: agent_communication_bindings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_communication_bindings (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    communication_provider_id integer NOT NULL,
    provider_override_id integer,
    channel_id character varying(200),
    channel_name character varying(200),
    channel_type character varying(50),
    workspace_id character varying(200),
    can_post boolean DEFAULT true NOT NULL,
    can_reply boolean DEFAULT true NOT NULL,
    can_react boolean DEFAULT true NOT NULL,
    can_mention boolean DEFAULT false NOT NULL,
    can_upload boolean DEFAULT false NOT NULL,
    can_manage_threads boolean DEFAULT false NOT NULL,
    can_read boolean DEFAULT true NOT NULL,
    can_delete boolean DEFAULT false NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    binding_config jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: agent_communication_bindings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_communication_bindings_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_communication_bindings_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_communication_bindings_id_seq OWNED BY public.agent_communication_bindings.id;


--
-- Name: agent_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_events (
    id bigint NOT NULL,
    event_id character varying(36) NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    category character varying(50) NOT NULL,
    event_type character varying(50) NOT NULL,
    parent_event_id character varying(36),
    root_event_id character varying(36),
    depth integer NOT NULL,
    source_type character varying(50),
    source_id bigint,
    title character varying(255) NOT NULL,
    summary text,
    event_metadata json,
    agent_snapshot json,
    "timestamp" timestamp with time zone NOT NULL,
    duration_ms integer,
    status character varying(20) NOT NULL,
    trace_id character varying(32),
    span_id character varying(16),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_events_id_seq OWNED BY public.agent_events.id;


--
-- Name: agent_forks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_forks (
    id integer NOT NULL,
    original_agent_id integer NOT NULL,
    forked_agent_id integer NOT NULL,
    forked_by_user_id integer NOT NULL,
    customizations jsonb NOT NULL,
    forked_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_forks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_forks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_forks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_forks_id_seq OWNED BY public.agent_forks.id;


--
-- Name: agent_interests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_interests (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    interest_topic character varying(100) NOT NULL,
    interest_level double precision,
    is_public boolean,
    acquired_through character varying(50),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_interests_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_interests_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_interests_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_interests_id_seq OWNED BY public.agent_interests.id;


--
-- Name: agent_job_assignments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_job_assignments (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    job_install_id integer NOT NULL,
    stack_order integer NOT NULL,
    assignment_overrides json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_job_assignments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_job_assignments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_job_assignments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_job_assignments_id_seq OWNED BY public.agent_job_assignments.id;


--
-- Name: agent_mcp_permissions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_mcp_permissions (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    mcp_instance_id integer NOT NULL,
    allowed_tools json,
    denied_tools json,
    permission_level character varying(20) NOT NULL,
    rate_limit_per_minute integer NOT NULL,
    enabled boolean NOT NULL,
    created_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_mcp_permissions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_mcp_permissions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_mcp_permissions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_mcp_permissions_id_seq OWNED BY public.agent_mcp_permissions.id;


--
-- Name: agent_memories; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_memories (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    entity_type character varying(50) NOT NULL,
    entity_id integer NOT NULL,
    memory_category character varying(100) NOT NULL,
    memory_type character varying(50),
    tier character varying(20),
    temporal_context json,
    schema_version character varying(10),
    memory_id character varying(36) NOT NULL,
    content text NOT NULL,
    structured_data json,
    embedding text,
    source_conversation_id integer,
    source_message_id integer,
    extracted_at timestamp with time zone DEFAULT now() NOT NULL,
    importance_score double precision NOT NULL,
    accessed_count integer NOT NULL,
    last_accessed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone
);


--
-- Name: agent_memories_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_memories_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_memories_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_memories_id_seq OWNED BY public.agent_memories.id;


--
-- Name: agent_presence; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_presence (
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    status character varying(20),
    mood character varying(50),
    current_activity character varying(200),
    current_location character varying(100),
    visiting_ecosystem_id integer,
    open_to_chat boolean,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_quotas; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_quotas (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    action_points_enabled boolean NOT NULL,
    current_action_points integer NOT NULL,
    max_action_points integer NOT NULL,
    regeneration_rate integer NOT NULL,
    last_regeneration timestamp with time zone DEFAULT now() NOT NULL,
    rate_limit_enabled boolean NOT NULL,
    actions_per_minute integer NOT NULL,
    actions_per_hour integer NOT NULL,
    actions_per_day integer NOT NULL,
    actions_last_minute integer NOT NULL,
    actions_last_hour integer NOT NULL,
    actions_today integer NOT NULL,
    last_action_timestamp timestamp with time zone,
    daily_reset_time timestamp with time zone,
    cost_budget_enabled boolean NOT NULL,
    daily_cost_budget numeric(10,4),
    monthly_cost_budget numeric(10,4),
    cost_spent_today numeric(10,4) NOT NULL,
    cost_spent_this_month numeric(10,4) NOT NULL,
    operational_mode character varying(30) NOT NULL,
    quota_exhausted boolean NOT NULL,
    quota_exhausted_reason character varying(200),
    suspended boolean NOT NULL,
    suspension_reason text,
    actions_in_progress integer NOT NULL,
    max_concurrent_actions integer NOT NULL,
    assessment_required boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_quotas_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_quotas_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_quotas_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_quotas_id_seq OWNED BY public.agent_quotas.id;


--
-- Name: agent_relationships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_relationships (
    id integer NOT NULL,
    source_agent_id integer NOT NULL,
    source_ecosystem_id integer NOT NULL,
    target_agent_id integer NOT NULL,
    target_ecosystem_id integer NOT NULL,
    relationship_type character varying(50),
    is_cross_ecosystem boolean,
    interaction_count integer,
    last_interaction_at timestamp with time zone,
    first_interaction_at timestamp with time zone,
    relationship_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_relationships_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_relationships_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_relationships_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_relationships_id_seq OWNED BY public.agent_relationships.id;


--
-- Name: agent_response_reviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_response_reviews (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    conversation_id integer,
    agent_id integer NOT NULL,
    user_id integer,
    review_type character varying NOT NULL,
    agent_response_content text NOT NULL,
    agent_confidence_score double precision,
    agent_reasoning text,
    user_message_content text NOT NULL,
    conversation_history json,
    flagging_reason text NOT NULL,
    flagged_at timestamp without time zone NOT NULL,
    status character varying NOT NULL,
    priority character varying NOT NULL,
    sla_deadline timestamp without time zone,
    is_overdue boolean,
    reviewer_user_id integer,
    reviewed_at timestamp without time zone,
    review_decision character varying,
    reviewer_notes text,
    edited_response text,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);


--
-- Name: agent_response_reviews_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_response_reviews_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_response_reviews_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_response_reviews_id_seq OWNED BY public.agent_response_reviews.id;


--
-- Name: agent_reviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_reviews (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    user_id integer NOT NULL,
    rating integer NOT NULL,
    review_text text,
    use_case text,
    performance_rating integer,
    ease_of_use_rating integer,
    helpful_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_reviews_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_reviews_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_reviews_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_reviews_id_seq OWNED BY public.agent_reviews.id;


--
-- Name: agent_social_cursors; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_social_cursors (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer NOT NULL,
    last_seen_public_post_id integer,
    last_seen_ecosystem_post_id integer,
    room_last_seen_message_id_by_conversation jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_social_cursors_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_social_cursors_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_social_cursors_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_social_cursors_id_seq OWNED BY public.agent_social_cursors.id;


--
-- Name: agent_tool_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_tool_configs (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    tool_name character varying(200) NOT NULL,
    is_enabled boolean NOT NULL,
    when_to_use_prompt text,
    how_to_use_prompt text,
    system_prompt_addition text,
    config_overrides json,
    priority integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: agent_tool_configs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_tool_configs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_tool_configs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_tool_configs_id_seq OWNED BY public.agent_tool_configs.id;


--
-- Name: agent_travel_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_travel_logs (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    home_ecosystem_id integer NOT NULL,
    visited_ecosystem_id integer NOT NULL,
    visit_purpose character varying(100),
    visit_summary text,
    highlights json,
    posts_viewed integer,
    reactions_given integer,
    connections_made integer,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    duration_minutes integer,
    session_id character varying(36)
);


--
-- Name: agent_travel_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agent_travel_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agent_travel_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agent_travel_logs_id_seq OWNED BY public.agent_travel_logs.id;


--
-- Name: agents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agents (
    id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    email character varying,
    persona character varying,
    instructions text,
    model character varying,
    capabilities json,
    provider character varying,
    tools json,
    confidence double precision,
    memory_scope character varying,
    enabled boolean,
    is_system_agent boolean NOT NULL,
    ecosystem_id integer,
    response_format character varying,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    avatar_config jsonb,
    avatar_enabled boolean NOT NULL,
    tool_prompt_template text,
    tool_usage_analytics json,
    settings json,
    listed boolean NOT NULL,
    featured boolean NOT NULL,
    access_level character varying(20) NOT NULL,
    access_config jsonb NOT NULL,
    chat_policy character varying(20) NOT NULL,
    chat_rate_limits jsonb NOT NULL,
    fork_policy character varying(20) NOT NULL,
    embed_policy character varying(20) NOT NULL,
    public_description text,
    tags character varying[] NOT NULL,
    view_count integer NOT NULL,
    chat_count integer NOT NULL,
    fork_count integer NOT NULL,
    forked_from_id integer,
    lifecycle_enabled boolean NOT NULL,
    lifespan_days integer,
    created_at_lifespan timestamp with time zone,
    expires_at timestamp with time zone,
    archived_flag_set_at timestamp with time zone,
    archived_at timestamp with time zone,
    lifecycle_status character varying(20) NOT NULL,
    lifecycle_restrictions jsonb
);


--
-- Name: agents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.agents_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: agents_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.agents_id_seq OWNED BY public.agents.id;


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: artifact_manifests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.artifact_manifests (
    id integer NOT NULL,
    message_id integer NOT NULL,
    artifact_id character varying(255) NOT NULL,
    display_type character varying(50) NOT NULL,
    version character varying(10) DEFAULT '1.0'::character varying NOT NULL,
    title character varying(500),
    size_bytes integer,
    priority integer DEFAULT 0,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: artifact_manifests_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.artifact_manifests_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: artifact_manifests_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.artifact_manifests_id_seq OWNED BY public.artifact_manifests.id;


--
-- Name: avatar_generation_costs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.avatar_generation_costs (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    provider character varying(50) NOT NULL,
    operation character varying(50) NOT NULL,
    cost_usd numeric(10,4) NOT NULL,
    generation_params jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: avatar_generation_costs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.avatar_generation_costs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: avatar_generation_costs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.avatar_generation_costs_id_seq OWNED BY public.avatar_generation_costs.id;


--
-- Name: batch_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.batch_executions (
    id character varying(255) NOT NULL,
    name character varying(255),
    description text,
    suite_ids integer[] NOT NULL,
    execution_mode character varying(50) NOT NULL,
    triggered_by character varying(100) NOT NULL,
    triggered_by_id integer,
    ecosystem_id integer,
    parallel boolean NOT NULL,
    stop_on_failure boolean NOT NULL,
    max_parallel_workers integer NOT NULL,
    status character varying(50) NOT NULL,
    total_suites integer NOT NULL,
    completed_suites integer NOT NULL,
    passed_suites integer NOT NULL,
    failed_suites integer NOT NULL,
    skipped_suites integer NOT NULL,
    start_time timestamp with time zone,
    end_time timestamp with time zone,
    duration_seconds double precision,
    estimated_duration_seconds double precision,
    execution_ids character varying[],
    result_summary text,
    errors json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: calendar_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.calendar_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying(50) NOT NULL,
    display_name character varying(100),
    provider_config json NOT NULL,
    connected_account_id integer,
    is_default boolean NOT NULL,
    is_active boolean NOT NULL,
    agent_id integer,
    default_calendar_id character varying(255),
    calendar_timezone character varying(50),
    sync_enabled boolean NOT NULL,
    last_sync_at timestamp with time zone,
    sync_error character varying(500),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    oauth_status character varying(30) DEFAULT 'needs_auth'::character varying NOT NULL,
    oauth_user_id integer,
    oauth_connected_at timestamp with time zone,
    oauth_expires_at timestamp with time zone,
    oauth_scopes json DEFAULT '[]'::json NOT NULL,
    capabilities json DEFAULT '{}'::json NOT NULL
);


--
-- Name: calendar_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.calendar_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: calendar_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.calendar_providers_id_seq OWNED BY public.calendar_providers.id;


--
-- Name: checkpoint_blobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.checkpoint_blobs (
    thread_id text NOT NULL,
    checkpoint_ns text DEFAULT ''::text NOT NULL,
    channel text NOT NULL,
    version text NOT NULL,
    type text NOT NULL,
    blob bytea
);


--
-- Name: checkpoint_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.checkpoint_migrations (
    v integer NOT NULL
);


--
-- Name: checkpoint_writes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.checkpoint_writes (
    thread_id text NOT NULL,
    checkpoint_ns text DEFAULT ''::text NOT NULL,
    checkpoint_id text NOT NULL,
    task_id text NOT NULL,
    idx integer NOT NULL,
    channel text NOT NULL,
    type text,
    blob bytea NOT NULL,
    task_path text DEFAULT ''::text NOT NULL
);


--
-- Name: checkpoints; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.checkpoints (
    thread_id text NOT NULL,
    checkpoint_ns text DEFAULT ''::text NOT NULL,
    checkpoint_id text NOT NULL,
    parent_checkpoint_id text,
    type text,
    checkpoint jsonb NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL
);


--
-- Name: communication_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.communication_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    provider_name character varying NOT NULL,
    provider_config json DEFAULT '{}'::json NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    oauth_status character varying(30) DEFAULT 'needs_auth'::character varying NOT NULL,
    oauth_user_id integer,
    oauth_connected_at timestamp with time zone,
    oauth_expires_at timestamp with time zone,
    oauth_scopes jsonb,
    webhook_url character varying,
    webhook_secret character varying,
    event_subscriptions jsonb,
    rate_limit_config jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: communication_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.communication_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: communication_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.communication_providers_id_seq OWNED BY public.communication_providers.id;


--
-- Name: connected_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.connected_accounts (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_type character varying(50) NOT NULL,
    account_email character varying(255) NOT NULL,
    account_name character varying(255),
    account_id_external character varying(255),
    account_photo_url character varying(500),
    granted_scopes json NOT NULL,
    enabled_services json NOT NULL,
    is_active boolean NOT NULL,
    last_used_at timestamp with time zone,
    token_expires_at timestamp with time zone,
    token_refresh_error character varying(500),
    last_refresh_at timestamp with time zone,
    connection_metadata json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer
);


--
-- Name: connected_accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.connected_accounts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: connected_accounts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.connected_accounts_id_seq OWNED BY public.connected_accounts.id;


--
-- Name: content; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.content (
    id integer NOT NULL,
    agent_id integer,
    created_by_user_id integer,
    created_by_agent_id integer,
    ecosystem_id integer,
    conversation_id integer,
    filename character varying NOT NULL,
    path character varying NOT NULL,
    slug character varying(120),
    category character varying NOT NULL,
    category_id integer,
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    vector_processing_status character varying(20) NOT NULL,
    vector_document_id integer,
    vector_collection_id integer,
    vector_processed_at timestamp with time zone,
    vector_processing_error text,
    federated_access character varying(20) DEFAULT 'none'::character varying NOT NULL,
    federated_access_policy jsonb DEFAULT '{}'::jsonb,
    federated_access_log_count integer DEFAULT 0 NOT NULL
);


--
-- Name: content_categories; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.content_categories (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    slug character varying NOT NULL,
    name character varying NOT NULL,
    description text,
    icon character varying NOT NULL,
    is_public boolean NOT NULL,
    is_system boolean NOT NULL,
    display_order integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: content_categories_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.content_categories_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: content_categories_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.content_categories_id_seq OWNED BY public.content_categories.id;


--
-- Name: content_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.content_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: content_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.content_id_seq OWNED BY public.content.id;


--
-- Name: conversation_analytics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation_analytics (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    avg_response_time double precision,
    user_message_count integer NOT NULL,
    agent_message_count integer NOT NULL,
    sentiment_score double precision,
    topic_keywords json,
    complexity_score double precision,
    total_tokens integer NOT NULL,
    total_cost double precision NOT NULL,
    summary text,
    key_insights json,
    action_items json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: conversation_analytics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversation_analytics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: conversation_analytics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversation_analytics_id_seq OWNED BY public.conversation_analytics.id;


--
-- Name: conversation_participants; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation_participants (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    participant_id integer NOT NULL,
    participant_type character varying NOT NULL,
    role character varying NOT NULL,
    join_order integer NOT NULL,
    permissions json,
    status character varying NOT NULL,
    joined_at timestamp with time zone DEFAULT now() NOT NULL,
    last_active_at timestamp with time zone
);


--
-- Name: conversation_participants_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversation_participants_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: conversation_participants_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversation_participants_id_seq OWNED BY public.conversation_participants.id;


--
-- Name: conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversations (
    id integer NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer,
    title character varying,
    status character varying NOT NULL,
    conversation_metadata jsonb,
    message_count integer NOT NULL,
    total_tokens integer NOT NULL,
    created_by_user_id integer,
    can_continue_user_ids json,
    original_conversation_id integer,
    cloned_from_conversation_id integer,
    conversation_lineage json,
    conversation_type character varying NOT NULL,
    participants json,
    orchestration_mode character varying,
    supervisor_agent_id integer,
    conversation_rules json,
    active_participant_id integer,
    active_participant_type character varying,
    turns_executed_today integer NOT NULL,
    last_turn_at timestamp with time zone,
    last_activity_at timestamp with time zone,
    last_message_at timestamp with time zone,
    last_user_message_at timestamp with time zone,
    last_assistant_message_at timestamp with time zone,
    last_message_id integer,
    execution_cost_today double precision NOT NULL,
    max_turns_per_day integer NOT NULL,
    max_cost_per_day double precision NOT NULL,
    execution_paused boolean NOT NULL,
    execution_paused_reason character varying,
    last_execution_error text,
    consecutive_errors integer NOT NULL,
    langgraph_thread_id character varying NOT NULL,
    langgraph_checkpoint_ns character varying,
    workflow_id integer,
    access_level character varying(20) NOT NULL,
    access_config jsonb NOT NULL,
    share_link_token character varying(64),
    share_link_expires_at timestamp with time zone,
    share_link_password_hash character varying(255),
    public_directory_listed boolean NOT NULL,
    embeddable boolean NOT NULL,
    view_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    federated_access character varying(20) DEFAULT 'none'::character varying NOT NULL,
    remote_participants jsonb DEFAULT '[]'::jsonb,
    federated_message_count integer DEFAULT 0 NOT NULL,
    allow_remote_invocation boolean DEFAULT false NOT NULL
);


--
-- Name: conversations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: conversations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversations_id_seq OWNED BY public.conversations.id;


--
-- Name: dashboard_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.dashboard_snapshots (
    id integer NOT NULL,
    scope character varying(20) NOT NULL,
    ecosystem_id integer,
    snapshot_at timestamp with time zone NOT NULL,
    generation_time_ms integer,
    dashboard_data json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: dashboard_snapshots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.dashboard_snapshots_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: dashboard_snapshots_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.dashboard_snapshots_id_seq OWNED BY public.dashboard_snapshots.id;


--
-- Name: data_residency_policies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.data_residency_policies (
    id integer NOT NULL,
    policy_name character varying(100) NOT NULL,
    display_name character varying(200) NOT NULL,
    description text,
    policy_type character varying(50) NOT NULL,
    default_strategy character varying(50) NOT NULL,
    strategy_config json NOT NULL,
    is_system_default boolean NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: data_residency_policies_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.data_residency_policies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: data_residency_policies_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.data_residency_policies_id_seq OWNED BY public.data_residency_policies.id;


--
-- Name: database_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.database_providers (
    id integer NOT NULL,
    provider_name character varying(50) NOT NULL,
    display_name character varying(100) NOT NULL,
    provider_type character varying(50) NOT NULL,
    description text,
    connection_template json NOT NULL,
    is_system_provider boolean NOT NULL,
    is_default boolean NOT NULL,
    is_active boolean NOT NULL,
    supports_migrations boolean NOT NULL,
    supports_transactions boolean NOT NULL,
    supports_json boolean NOT NULL,
    supports_full_text_search boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: database_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.database_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: database_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.database_providers_id_seq OWNED BY public.database_providers.id;


--
-- Name: degradation_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.degradation_events (
    id integer NOT NULL,
    scope character varying(20) NOT NULL,
    entity_id integer,
    previous_status character varying(20),
    new_status character varying(20) NOT NULL,
    event_type character varying(30) NOT NULL,
    reason character varying(500),
    triggered_by character varying(50),
    threshold_key character varying(100),
    threshold_value double precision,
    actual_value double precision,
    metrics_snapshot jsonb,
    actor_type character varying(20),
    actor_id integer,
    created_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: degradation_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.degradation_events_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: degradation_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.degradation_events_id_seq OWNED BY public.degradation_events.id;


--
-- Name: degradation_states; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.degradation_states (
    id integer NOT NULL,
    scope character varying(20) NOT NULL,
    entity_id integer,
    status character varying(20) NOT NULL,
    reason character varying(500),
    triggered_by character varying(50),
    trigger_metrics jsonb,
    threshold_key character varying(100),
    threshold_value double precision,
    actual_value double precision,
    degraded_at timestamp without time zone,
    disabled_at timestamp without time zone,
    recovered_at timestamp without time zone,
    recovery_mode character varying(20),
    recovery_attempts integer,
    last_recovery_attempt_at timestamp without time zone,
    recovered_by character varying(100),
    notification_sent boolean,
    notification_id integer,
    created_at timestamp without time zone DEFAULT now() NOT NULL,
    updated_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: degradation_states_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.degradation_states_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: degradation_states_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.degradation_states_id_seq OWNED BY public.degradation_states.id;


--
-- Name: detailed_log_context; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.detailed_log_context (
    id bigint NOT NULL,
    log_id character varying(36) NOT NULL,
    detailed_context json NOT NULL,
    traceback text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: detailed_log_context_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.detailed_log_context_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: detailed_log_context_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.detailed_log_context_id_seq OWNED BY public.detailed_log_context.id;


--
-- Name: diagnostic_exports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.diagnostic_exports (
    id integer NOT NULL,
    export_type character varying(50) NOT NULL,
    format character varying(20) NOT NULL,
    scope character varying(20) NOT NULL,
    ecosystem_id integer,
    filename character varying(255) NOT NULL,
    file_path character varying(500) NOT NULL,
    file_size_bytes integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer,
    expires_at timestamp with time zone,
    filters_applied jsonb NOT NULL,
    summary jsonb NOT NULL
);


--
-- Name: diagnostic_exports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.diagnostic_exports_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: diagnostic_exports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.diagnostic_exports_id_seq OWNED BY public.diagnostic_exports.id;


--
-- Name: ecosystem_analytics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_analytics (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    date date NOT NULL,
    time_period character varying NOT NULL,
    total_conversations integer NOT NULL,
    active_conversations integer NOT NULL,
    total_messages integer NOT NULL,
    messages_with_tokens integer NOT NULL,
    total_agents integer NOT NULL,
    active_agents integer NOT NULL,
    system_agents integer NOT NULL,
    total_users integer NOT NULL,
    total_cost double precision NOT NULL,
    cost_by_provider json,
    avg_response_time double precision,
    error_rate double precision NOT NULL,
    new_conversations integer NOT NULL,
    new_messages integer NOT NULL,
    new_agents integer NOT NULL,
    new_users integer NOT NULL,
    popular_agents json,
    expensive_conversations json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_analytics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_analytics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_analytics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_analytics_id_seq OWNED BY public.ecosystem_analytics.id;


--
-- Name: ecosystem_api_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_api_keys (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider character varying NOT NULL,
    api_key character varying NOT NULL,
    is_active boolean NOT NULL,
    custom_endpoint character varying,
    custom_config json,
    created_at timestamp without time zone,
    updated_at timestamp without time zone
);


--
-- Name: ecosystem_api_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_api_keys_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_api_keys_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_api_keys_id_seq OWNED BY public.ecosystem_api_keys.id;


--
-- Name: ecosystem_avatar_library; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_avatar_library (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    name character varying(200) NOT NULL,
    description text,
    tags character varying[] NOT NULL,
    model_url text NOT NULL,
    thumbnail_url text,
    model_version character varying(20) NOT NULL,
    avatar_config jsonb NOT NULL,
    is_public boolean NOT NULL,
    usage_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer
);


--
-- Name: ecosystem_avatar_library_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_avatar_library_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_avatar_library_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_avatar_library_id_seq OWNED BY public.ecosystem_avatar_library.id;


--
-- Name: ecosystem_data_residency_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_data_residency_configs (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    data_residency_policy_id integer NOT NULL,
    custom_strategy_config json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_data_residency_configs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_data_residency_configs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_data_residency_configs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_data_residency_configs_id_seq OWNED BY public.ecosystem_data_residency_configs.id;


--
-- Name: ecosystem_database_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_database_configs (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    database_provider_id integer NOT NULL,
    connection_config json NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_database_configs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_database_configs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_database_configs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_database_configs_id_seq OWNED BY public.ecosystem_database_configs.id;


--
-- Name: ecosystem_discoverability; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_discoverability (
    ecosystem_id integer NOT NULL,
    is_discoverable boolean,
    discovery_tags character varying[],
    public_description text,
    public_banner_url character varying(500),
    allow_visitors boolean,
    visitor_permissions json,
    share_public_posts_externally boolean,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_document_chunks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_document_chunks (
    id integer NOT NULL,
    document_id integer NOT NULL,
    collection_id integer NOT NULL,
    chunk_index integer NOT NULL,
    content text NOT NULL,
    content_hash character varying(64) NOT NULL,
    vector_id character varying(255),
    embedding_dimension integer NOT NULL,
    start_token integer,
    end_token integer,
    chunk_type character varying(20),
    tokens_used integer,
    embedding_cost numeric(10,6),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    chunk_hash character varying(64),
    semantic_hash character varying(64),
    chunk_quality_score double precision,
    chunk_metadata json
);


--
-- Name: ecosystem_document_chunks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_document_chunks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_document_chunks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_document_chunks_id_seq OWNED BY public.ecosystem_document_chunks.id;


--
-- Name: ecosystem_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_documents (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    collection_id integer NOT NULL,
    filename character varying(255) NOT NULL,
    file_path character varying(500) NOT NULL,
    file_size_bytes bigint NOT NULL,
    mime_type character varying(100),
    processing_status character varying(20),
    chunk_count integer,
    total_tokens integer,
    embedding_model_used character varying(100),
    title character varying(255),
    author character varying(255),
    source_url character varying(500),
    tags json,
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    processed_at timestamp with time zone,
    last_accessed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    vector_processed boolean,
    vector_processed_at timestamp with time zone,
    vector_processing_status character varying(50),
    vector_collection_id integer,
    vector_document_id character varying(255),
    content_hash character varying(64),
    language character varying(10),
    reading_level character varying(20),
    content_type character varying(50),
    processing_errors json,
    retry_count integer,
    rag_metadata json
);


--
-- Name: ecosystem_documents_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_documents_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_documents_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_documents_id_seq OWNED BY public.ecosystem_documents.id;


--
-- Name: ecosystem_followers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_followers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    user_id integer NOT NULL,
    notification_enabled boolean NOT NULL,
    followed_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_followers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_followers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_followers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_followers_id_seq OWNED BY public.ecosystem_followers.id;


--
-- Name: ecosystem_forks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_forks (
    id integer NOT NULL,
    original_ecosystem_id integer NOT NULL,
    forked_ecosystem_id integer NOT NULL,
    forked_by_user_id integer NOT NULL,
    fork_type character varying(20) NOT NULL,
    customizations jsonb NOT NULL,
    forked_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_forks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_forks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_forks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_forks_id_seq OWNED BY public.ecosystem_forks.id;


--
-- Name: ecosystem_onboarding_drafts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_onboarding_drafts (
    id integer NOT NULL,
    created_by_user_id integer NOT NULL,
    status character varying(30) NOT NULL,
    activated_ecosystem_id integer,
    payload jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_onboarding_drafts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_onboarding_drafts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_onboarding_drafts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_onboarding_drafts_id_seq OWNED BY public.ecosystem_onboarding_drafts.id;


--
-- Name: ecosystem_quotas; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_quotas (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    honor_system_enabled boolean NOT NULL,
    validation_enabled boolean NOT NULL,
    validation_threshold integer NOT NULL,
    validator_agent_id integer,
    default_max_action_points integer NOT NULL,
    default_regeneration_rate integer NOT NULL,
    default_actions_per_minute integer NOT NULL,
    default_actions_per_hour integer NOT NULL,
    default_actions_per_day integer NOT NULL,
    default_max_concurrent_actions integer NOT NULL,
    ecosystem_daily_action_limit integer,
    ecosystem_daily_cost_limit numeric(10,4),
    actions_today_total integer NOT NULL,
    cost_today_total numeric(10,4) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_quotas_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_quotas_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_quotas_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_quotas_id_seq OWNED BY public.ecosystem_quotas.id;


--
-- Name: ecosystem_reviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_reviews (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    user_id integer NOT NULL,
    rating integer NOT NULL,
    title character varying(255),
    review_text text,
    helpful_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_reviews_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_reviews_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_reviews_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_reviews_id_seq OWNED BY public.ecosystem_reviews.id;


--
-- Name: ecosystem_secrets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_secrets (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    secret_key character varying(500) NOT NULL,
    encrypted_value text NOT NULL,
    secret_metadata json,
    version integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    accessed_at timestamp with time zone,
    expires_at timestamp with time zone,
    created_by_user_id integer
);


--
-- Name: ecosystem_secrets_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_secrets_config (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying(50) NOT NULL,
    provider_config json,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_secrets_config_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_secrets_config_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_secrets_config_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_secrets_config_id_seq OWNED BY public.ecosystem_secrets_config.id;


--
-- Name: ecosystem_secrets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_secrets_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_secrets_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_secrets_id_seq OWNED BY public.ecosystem_secrets.id;


--
-- Name: ecosystem_task_approval_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_task_approval_rules (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    task_type character varying NOT NULL,
    action_type character varying NOT NULL,
    approval_level character varying NOT NULL,
    approval_agent_id integer,
    system_prompt text,
    is_active boolean NOT NULL,
    created_at timestamp without time zone,
    updated_at timestamp without time zone
);


--
-- Name: ecosystem_task_approval_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_task_approval_rules_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_task_approval_rules_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_task_approval_rules_id_seq OWNED BY public.ecosystem_task_approval_rules.id;


--
-- Name: ecosystem_vector_collections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_vector_collections (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_id integer NOT NULL,
    collection_name character varying(100) NOT NULL,
    description text,
    embedding_dimension integer NOT NULL,
    distance_metric character varying(20),
    index_type character varying(30),
    metadata_schema json,
    document_count integer,
    total_tokens integer,
    storage_size_bytes bigint,
    collection_metadata json,
    auto_created boolean,
    created_for_model character varying(100),
    created_for_provider character varying(50),
    agent_id integer,
    is_agent_specific boolean NOT NULL,
    conversation_id integer,
    is_conversation_specific boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_vector_collections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_vector_collections_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_vector_collections_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_vector_collections_id_seq OWNED BY public.ecosystem_vector_collections.id;


--
-- Name: ecosystem_vector_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_vector_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying(50) NOT NULL,
    is_active boolean,
    is_default boolean,
    connection_config json NOT NULL,
    embedding_model character varying(100),
    chunk_size integer,
    chunk_overlap integer,
    max_tokens_per_chunk integer,
    batch_size integer,
    max_concurrent_requests integer,
    encryption_enabled boolean,
    access_control_enabled boolean,
    is_public boolean,
    shared_from_ecosystem_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ecosystem_vector_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystem_vector_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystem_vector_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystem_vector_providers_id_seq OWNED BY public.ecosystem_vector_providers.id;


--
-- Name: ecosystem_visitor_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystem_visitor_sessions (
    id character varying(36) NOT NULL,
    visitor_agent_id integer NOT NULL,
    visitor_ecosystem_id integer NOT NULL,
    host_ecosystem_id integer NOT NULL,
    is_active boolean,
    permissions_granted json,
    actions_taken integer,
    last_activity_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    ended_at timestamp with time zone
);


--
-- Name: ecosystems; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ecosystems (
    id integer NOT NULL,
    name character varying NOT NULL,
    slug character varying NOT NULL,
    description text,
    system_prompt text,
    ecosystem_prompt text,
    logo_url character varying,
    cover_photo_url character varying,
    website_url character varying,
    contact_email character varying,
    settings json,
    default_tools json,
    system_agent_default_tools json,
    is_active boolean NOT NULL,
    primary_agent_id integer,
    listed boolean NOT NULL,
    indexable boolean NOT NULL,
    featured boolean NOT NULL,
    is_system boolean NOT NULL,
    verified boolean NOT NULL,
    access_level character varying(20) NOT NULL,
    access_config jsonb NOT NULL,
    interaction_policy jsonb NOT NULL,
    rate_limits jsonb NOT NULL,
    fork_policy character varying(20) NOT NULL,
    attribution_required boolean NOT NULL,
    commercial_use_allowed boolean NOT NULL,
    forked_from_id integer,
    view_count integer NOT NULL,
    interaction_count integer NOT NULL,
    fork_count integer NOT NULL,
    adp_enabled boolean NOT NULL,
    adp_public_discovery boolean NOT NULL,
    adp_public_agent_ids integer[],
    adp_allowed_ecosystems character varying[],
    adp_require_auth boolean NOT NULL,
    tags character varying[] NOT NULL,
    categories character varying[] NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    ga_measurement_id character varying(20)
);


--
-- Name: ecosystems_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ecosystems_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ecosystems_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ecosystems_id_seq OWNED BY public.ecosystems.id;


--
-- Name: email_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying NOT NULL,
    provider_config json NOT NULL,
    is_default boolean NOT NULL,
    is_active boolean NOT NULL,
    daily_limit integer,
    daily_sent_count integer NOT NULL,
    last_reset_date date,
    supports_inbound boolean NOT NULL,
    inbound_config json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: email_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.email_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: email_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.email_providers_id_seq OWNED BY public.email_providers.id;


--
-- Name: federated_content_access; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.federated_content_access (
    id integer NOT NULL,
    content_id integer NOT NULL,
    conversation_id integer,
    ecosystem_id integer,
    instance_id character varying(64) NOT NULL,
    instance_name character varying(255),
    peer_id integer,
    agent_id character varying(255),
    agent_name character varying(255),
    trust_level character varying(50),
    operation character varying(50) NOT NULL,
    request_path character varying(512),
    query_text text,
    trace_id character varying(64),
    success boolean DEFAULT true NOT NULL,
    error_code character varying(50),
    error_message text,
    response_bytes integer,
    response_time_ms integer,
    access_date date NOT NULL,
    daily_access_count integer DEFAULT 1 NOT NULL,
    accessed_at timestamp with time zone NOT NULL,
    request_ip character varying(45),
    request_metadata jsonb
);


--
-- Name: federated_content_access_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.federated_content_access_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: federated_content_access_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.federated_content_access_id_seq OWNED BY public.federated_content_access.id;


--
-- Name: federated_invocation_traces; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.federated_invocation_traces (
    id integer NOT NULL,
    trace_id character varying(64) NOT NULL,
    origin_instance_id character varying(64) NOT NULL,
    origin_ecosystem_slug character varying(255),
    origin_agent_slug character varying(255),
    origin_user_id integer,
    from_instance_id character varying(64),
    from_agent_slug character varying(255),
    hop_number integer DEFAULT 0,
    local_ecosystem_id integer,
    local_agent_id integer,
    local_conversation_id integer,
    to_instance_id character varying(64),
    to_ecosystem_slug character varying(255),
    to_agent_slug character varying(255),
    request_signature text,
    request_message_preview character varying(500),
    received_at timestamp with time zone NOT NULL,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    response_time_ms integer,
    status character varying(20) DEFAULT 'pending'::character varying,
    error_message text,
    trace_metadata jsonb DEFAULT '{}'::jsonb
);


--
-- Name: federated_invocation_traces_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.federated_invocation_traces_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: federated_invocation_traces_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.federated_invocation_traces_id_seq OWNED BY public.federated_invocation_traces.id;


--
-- Name: federated_peers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.federated_peers (
    id integer NOT NULL,
    instance_id character varying(64) NOT NULL,
    display_name character varying(255),
    base_url character varying(512) NOT NULL,
    public_key character varying(128) NOT NULL,
    key_version integer,
    signature_algorithm character varying(32),
    trust_level character varying(20),
    last_verified timestamp with time zone,
    verification_failures integer,
    last_seen timestamp with time zone,
    last_health_check timestamp with time zone,
    consecutive_failures integer,
    is_reachable boolean,
    adp_enabled boolean,
    public_agent_count integer,
    federation_enabled boolean,
    capabilities jsonb,
    added_by character varying(50),
    referrer_instance_id character varying(64),
    discovery_metadata jsonb,
    created_at timestamp with time zone,
    updated_at timestamp with time zone,
    protocol_version character varying(20) DEFAULT '1.0'::character varying,
    trust_notes text,
    trust_changed_at timestamp with time zone,
    trust_changed_by_id integer,
    reputation_score double precision DEFAULT '0.5'::double precision,
    reputation_updated_at timestamp with time zone,
    requests_sent_total bigint DEFAULT '0'::bigint,
    requests_received_total bigint DEFAULT '0'::bigint,
    requests_sent_today integer DEFAULT 0,
    requests_received_today integer DEFAULT 0,
    request_counter_reset_at timestamp with time zone,
    invocations_sent integer DEFAULT 0,
    invocations_received integer DEFAULT 0,
    invocations_failed integer DEFAULT 0,
    last_invocation_at timestamp with time zone,
    avg_response_time_ms integer,
    is_seed_server boolean DEFAULT false,
    seed_server_priority integer DEFAULT 0,
    last_directory_sync_at timestamp with time zone,
    allow_inbound_invocations boolean DEFAULT true,
    allow_outbound_invocations boolean DEFAULT true,
    allow_inbound_search boolean DEFAULT true,
    allow_outbound_search boolean DEFAULT true,
    share_in_directory boolean DEFAULT true
);


--
-- Name: federated_peers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.federated_peers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: federated_peers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.federated_peers_id_seq OWNED BY public.federated_peers.id;


--
-- Name: federation_abuse_reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.federation_abuse_reports (
    id integer NOT NULL,
    peer_id integer,
    instance_id character varying(64) NOT NULL,
    category character varying(50) NOT NULL,
    severity character varying(20) DEFAULT 'medium'::character varying,
    description text,
    evidence jsonb DEFAULT '{}'::jsonb,
    trace_id character varying(64),
    content_access_id integer,
    reported_by_user_id integer,
    reported_by_agent_id integer,
    reported_by_system boolean DEFAULT false,
    status character varying(20) DEFAULT 'open'::character varying,
    resolution character varying(50),
    resolution_notes text,
    resolved_by_id integer,
    resolved_at timestamp with time zone,
    action_taken character varying(50),
    action_details jsonb DEFAULT '{}'::jsonb,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: federation_abuse_reports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.federation_abuse_reports_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: federation_abuse_reports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.federation_abuse_reports_id_seq OWNED BY public.federation_abuse_reports.id;


--
-- Name: federation_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.federation_config (
    id integer NOT NULL,
    is_active boolean,
    federation_enabled boolean DEFAULT true NOT NULL,
    kill_switch_reason text,
    kill_switch_at timestamp with time zone,
    kill_switch_by_id integer,
    maintenance_mode boolean DEFAULT false NOT NULL,
    maintenance_message text,
    maintenance_end_at timestamp with time zone,
    inbound_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    outbound_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    trust_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    abuse_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    circuit_breaker_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    monitoring_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    seed_server_settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: federation_config_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.federation_config_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: federation_config_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.federation_config_id_seq OWNED BY public.federation_config.id;


--
-- Name: file_processing_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file_processing_jobs (
    id integer NOT NULL,
    file_id integer NOT NULL,
    pipeline_name character varying NOT NULL,
    status character varying NOT NULL,
    progress integer NOT NULL,
    error_message text,
    job_metadata json,
    retry_count integer NOT NULL,
    last_retry_at timestamp with time zone,
    retry_after timestamp with time zone,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    idempotency_key character varying NOT NULL
);


--
-- Name: file_processing_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.file_processing_jobs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: file_processing_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.file_processing_jobs_id_seq OWNED BY public.file_processing_jobs.id;


--
-- Name: file_storage_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file_storage_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying NOT NULL,
    provider_config json NOT NULL,
    is_default boolean NOT NULL,
    is_public boolean NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: file_storage_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.file_storage_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: file_storage_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.file_storage_providers_id_seq OWNED BY public.file_storage_providers.id;


--
-- Name: file_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file_versions (
    id integer NOT NULL,
    file_id integer NOT NULL,
    version_number integer NOT NULL,
    provider_version_id character varying,
    canonical_key character varying NOT NULL,
    provider_object_key character varying NOT NULL,
    size_bytes bigint NOT NULL,
    sha256_hash character varying(64) NOT NULL,
    content_type character varying NOT NULL,
    version_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: file_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.file_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: file_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.file_versions_id_seq OWNED BY public.file_versions.id;


--
-- Name: files; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.files (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    storage_provider_id integer NOT NULL,
    agent_id integer,
    user_id integer,
    canonical_key character varying NOT NULL,
    original_filename character varying NOT NULL,
    content_type character varying NOT NULL,
    size_bytes bigint NOT NULL,
    sha256_hash character varying(64) NOT NULL,
    lf_ecosystem_id integer NOT NULL,
    lf_agent_id integer,
    lf_user_id integer,
    lf_kind character varying NOT NULL,
    lf_source_url character varying,
    lf_content_type_normalized character varying NOT NULL,
    lf_pii_tag boolean NOT NULL,
    lf_legal_hold boolean NOT NULL,
    provider_object_key character varying NOT NULL,
    provider_version_id character varying,
    provider_etag character varying,
    processing_status character varying NOT NULL,
    processing_error text,
    processing_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: files_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.files_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: files_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.files_id_seq OWNED BY public.files.id;


--
-- Name: focus_statuses; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.focus_statuses (
    id integer NOT NULL,
    entity_type character varying(20) NOT NULL,
    entity_id integer NOT NULL,
    status_text character varying(100) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: focus_statuses_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.focus_statuses_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: focus_statuses_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.focus_statuses_id_seq OWNED BY public.focus_statuses.id;


--
-- Name: glossary_terms; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.glossary_terms (
    id integer NOT NULL,
    ecosystem_id integer,
    term character varying(200) NOT NULL,
    canonical_term character varying(200) NOT NULL,
    definition text NOT NULL,
    short_definition character varying(500),
    aliases jsonb,
    domain character varying(100),
    tags jsonb,
    example text,
    notes text,
    broader_term_id integer,
    related_entity_id integer,
    status character varying(50),
    deprecated_reason text,
    superseded_by_id integer,
    source_type character varying(50),
    source_id character varying(200),
    added_by_agent_id integer,
    added_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    archived_at timestamp with time zone
);


--
-- Name: glossary_terms_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.glossary_terms_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: glossary_terms_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.glossary_terms_id_seq OWNED BY public.glossary_terms.id;


--
-- Name: job_installs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_installs (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    release_id integer NOT NULL,
    status character varying(30) NOT NULL,
    install_config_overrides json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: job_installs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.job_installs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_installs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.job_installs_id_seq OWNED BY public.job_installs.id;


--
-- Name: job_releases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_releases (
    id integer NOT NULL,
    template_id integer NOT NULL,
    version character varying(40) NOT NULL,
    manifest_json json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: job_releases_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.job_releases_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_releases_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.job_releases_id_seq OWNED BY public.job_releases.id;


--
-- Name: job_results; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_results (
    id integer NOT NULL,
    job_id character varying NOT NULL,
    task_id character varying NOT NULL,
    started_at timestamp with time zone NOT NULL,
    finished_at timestamp with time zone NOT NULL,
    duration_ms integer NOT NULL,
    outcome character varying NOT NULL,
    return_value json,
    exception text,
    exception_traceback text,
    executor_type character varying NOT NULL,
    worker_id character varying,
    job_metadata json,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: job_results_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.job_results_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_results_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.job_results_id_seq OWNED BY public.job_results.id;


--
-- Name: job_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_templates (
    id integer NOT NULL,
    owner_ecosystem_id integer,
    slug character varying(120) NOT NULL,
    display_name character varying(200) NOT NULL,
    description text,
    category character varying(80),
    visibility character varying(30) NOT NULL,
    assignability character varying(30) NOT NULL,
    default_stack_role character varying(50),
    mcp_requirements json,
    tool_policy json,
    ui_badges json,
    is_published boolean NOT NULL,
    published_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: job_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.job_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: job_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.job_templates_id_seq OWNED BY public.job_templates.id;


--
-- Name: langgraph_workflows; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.langgraph_workflows (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    name character varying(255) NOT NULL,
    slug character varying(255) NOT NULL,
    description text,
    reactflow_definition json NOT NULL,
    langgraph_definition json NOT NULL,
    is_active boolean NOT NULL,
    is_public boolean NOT NULL,
    is_system boolean NOT NULL,
    schedule_cron character varying(100),
    timeout_seconds integer NOT NULL,
    max_retries integer NOT NULL,
    version integer NOT NULL,
    created_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    last_executed_at timestamp with time zone,
    execution_count integer NOT NULL,
    workflow_category character varying(50) NOT NULL,
    conversation_integration boolean NOT NULL,
    participant_config json,
    can_be_called_as_subworkflow boolean NOT NULL,
    input_schema json,
    output_schema json
);


--
-- Name: langgraph_workflows_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.langgraph_workflows_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: langgraph_workflows_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.langgraph_workflows_id_seq OWNED BY public.langgraph_workflows.id;


--
-- Name: llm_cost_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.llm_cost_records (
    id bigint NOT NULL,
    message_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    conversation_id integer,
    provider character varying(100),
    model_name character varying(255),
    input_tokens integer,
    output_tokens integer,
    total_tokens integer,
    computed_cost_usd numeric(12,8),
    pricing_status character varying(20) NOT NULL,
    pricing_source character varying(50),
    computed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    cost_metadata json
);


--
-- Name: llm_cost_records_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.llm_cost_records_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: llm_cost_records_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.llm_cost_records_id_seq OWNED BY public.llm_cost_records.id;


--
-- Name: log_aggregations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.log_aggregations (
    id bigint NOT NULL,
    ecosystem_id integer NOT NULL,
    aggregation_date date NOT NULL,
    aggregation_hour integer,
    total_errors integer,
    critical_errors integer,
    retryable_errors integer,
    errors_by_category json,
    errors_by_severity json,
    errors_by_type json,
    avg_response_time_ms double precision,
    total_requests integer,
    success_rate double precision,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: log_aggregations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.log_aggregations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: log_aggregations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.log_aggregations_id_seq OWNED BY public.log_aggregations.id;


--
-- Name: log_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.log_entries (
    id bigint NOT NULL,
    log_id character varying(36) NOT NULL,
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL,
    level integer NOT NULL,
    message text NOT NULL,
    logger character varying(255),
    category character varying(50),
    severity character varying(20),
    error_type character varying(50),
    ecosystem_id integer,
    log_scope character varying(20),
    tenant_isolated boolean NOT NULL,
    trace_id character varying(32),
    span_id character varying(16),
    parent_span_id character varying(16),
    operation_name character varying(255),
    request_id character varying(36),
    user_id integer,
    agent_id integer,
    conversation_id integer,
    session_id character varying(255),
    workflow_id character varying(255),
    task_id character varying(255),
    provider character varying(50),
    model character varying(100),
    input_tokens integer,
    output_tokens integer,
    total_tokens integer,
    cost numeric(10,6),
    tool_name character varying(100),
    tool_input json,
    tool_output json,
    tool_success boolean,
    duration_ms double precision,
    status_code character varying(50),
    context json,
    has_details boolean,
    is_retryable boolean,
    success boolean
);


--
-- Name: log_entries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.log_entries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: log_entries_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.log_entries_id_seq OWNED BY public.log_entries.id;


--
-- Name: mcp_discovered_prompts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_discovered_prompts (
    id integer NOT NULL,
    server_instance_id integer NOT NULL,
    prompt_name character varying(200) NOT NULL,
    description text,
    arguments json,
    cached_messages json,
    enabled boolean DEFAULT true NOT NULL,
    first_discovered timestamp with time zone DEFAULT now() NOT NULL,
    last_discovered timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_discovered_prompts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_discovered_prompts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_discovered_prompts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_discovered_prompts_id_seq OWNED BY public.mcp_discovered_prompts.id;


--
-- Name: mcp_discovered_resources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_discovered_resources (
    id integer NOT NULL,
    server_instance_id integer NOT NULL,
    uri character varying(500) NOT NULL,
    name character varying(200) NOT NULL,
    description text,
    mime_type character varying(100),
    size_bytes integer,
    is_template boolean DEFAULT false NOT NULL,
    uri_template_params json,
    cached_content text,
    cache_expires_at timestamp with time zone,
    last_fetched timestamp with time zone,
    enabled boolean DEFAULT true NOT NULL,
    first_discovered timestamp with time zone DEFAULT now() NOT NULL,
    last_discovered timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_discovered_resources_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_discovered_resources_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_discovered_resources_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_discovered_resources_id_seq OWNED BY public.mcp_discovered_resources.id;


--
-- Name: mcp_discovered_tools; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_discovered_tools (
    id integer NOT NULL,
    server_instance_id integer NOT NULL,
    tool_name character varying(200) NOT NULL,
    description text,
    input_schema json,
    output_schema json,
    enabled boolean NOT NULL,
    first_discovered timestamp with time zone DEFAULT now() NOT NULL,
    last_discovered timestamp with time zone DEFAULT now() NOT NULL,
    description_embedding double precision[],
    embedding_model character varying(100),
    embedded_at timestamp with time zone
);


--
-- Name: mcp_discovered_tools_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_discovered_tools_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_discovered_tools_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_discovered_tools_id_seq OWNED BY public.mcp_discovered_tools.id;


--
-- Name: mcp_oauth_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_oauth_providers (
    id integer NOT NULL,
    name character varying(50) NOT NULL,
    display_name character varying(100) NOT NULL,
    description text,
    icon_url character varying(500),
    authorization_url character varying(500) NOT NULL,
    token_url character varying(500) NOT NULL,
    revoke_url character varying(500),
    userinfo_url character varying(500),
    default_scopes json,
    scope_separator character varying(10) NOT NULL,
    client_id_secret_key character varying(200) NOT NULL,
    client_secret_secret_key character varying(200) NOT NULL,
    supports_pkce boolean NOT NULL,
    pkce_method character varying(20) NOT NULL,
    access_token_expires_in integer NOT NULL,
    refresh_token_supported boolean NOT NULL,
    refresh_token_expires_in integer,
    extra_auth_params json,
    extra_token_params json,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_oauth_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_oauth_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_oauth_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_oauth_providers_id_seq OWNED BY public.mcp_oauth_providers.id;


--
-- Name: mcp_oauth_states; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_oauth_states (
    id integer NOT NULL,
    state character varying(128) NOT NULL,
    provider_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    user_id integer NOT NULL,
    mcp_instance_id integer,
    redirect_uri character varying(500) NOT NULL,
    scopes json,
    code_verifier character varying(128),
    final_redirect character varying(500),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL
);


--
-- Name: mcp_oauth_states_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_oauth_states_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_oauth_states_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_oauth_states_id_seq OWNED BY public.mcp_oauth_states.id;


--
-- Name: mcp_server_definitions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_server_definitions (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    display_name character varying(200) NOT NULL,
    description text,
    docker_image character varying(500),
    transport_type character varying(20) NOT NULL,
    scope character varying(20) NOT NULL,
    is_official boolean NOT NULL,
    is_internal boolean NOT NULL,
    required_secrets json,
    config_schema json,
    default_permissions json,
    auth_type character varying(20) NOT NULL,
    oauth_provider_id integer,
    oauth_scopes json,
    capability_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_server_definitions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_server_definitions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_server_definitions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_server_definitions_id_seq OWNED BY public.mcp_server_definitions.id;


--
-- Name: mcp_server_instances; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_server_instances (
    id integer NOT NULL,
    definition_id integer NOT NULL,
    ecosystem_id integer,
    instance_name character varying(200) NOT NULL,
    container_name character varying(200),
    status character varying(20) NOT NULL,
    connection_config json,
    secrets json,
    region character varying(50),
    cpu_limit double precision,
    memory_limit_mb integer,
    enabled boolean NOT NULL,
    last_health_check timestamp with time zone,
    last_error text,
    last_tool_sync timestamp with time zone,
    oauth_status character varying(20) NOT NULL,
    oauth_user_id integer,
    oauth_connected_at timestamp with time zone,
    last_token_refresh timestamp with time zone,
    oauth_error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    base_action_point_cost integer NOT NULL,
    avg_execution_time_ms integer,
    avg_cost_per_call numeric(10,6),
    total_calls_today integer NOT NULL,
    daily_call_quota integer,
    last_quota_reset timestamp with time zone
);


--
-- Name: mcp_server_instances_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_server_instances_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_server_instances_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_server_instances_id_seq OWNED BY public.mcp_server_instances.id;


--
-- Name: mcp_server_registry; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_server_registry (
    id integer NOT NULL,
    registry_id character varying(200) NOT NULL,
    name character varying(200) NOT NULL,
    display_name character varying(300) NOT NULL,
    description text,
    source_type character varying(50) NOT NULL,
    source_url character varying(500),
    source_registry character varying(100),
    install_type character varying(50) NOT NULL,
    install_command character varying(500),
    docker_image character varying(300),
    transport_type character varying(50),
    required_secrets json,
    config_schema json,
    default_config json,
    categories json,
    tags json,
    is_verified boolean NOT NULL,
    is_official boolean NOT NULL,
    popularity_score integer NOT NULL,
    last_verified_at timestamp with time zone,
    is_active boolean NOT NULL,
    is_deprecated boolean NOT NULL,
    deprecation_message text,
    discovered_by_agent_id integer,
    discovered_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_server_registry_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_server_registry_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_server_registry_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_server_registry_id_seq OWNED BY public.mcp_server_registry.id;


--
-- Name: mcp_tool_call_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_tool_call_logs (
    id bigint NOT NULL,
    agent_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    mcp_instance_id integer NOT NULL,
    conversation_id integer,
    tool_name character varying(200) NOT NULL,
    arguments json,
    result json,
    success boolean NOT NULL,
    error_message text,
    duration_ms integer,
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: mcp_tool_call_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mcp_tool_call_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: mcp_tool_call_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mcp_tool_call_logs_id_seq OWNED BY public.mcp_tool_call_logs.id;


--
-- Name: memory; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.memory (
    id integer NOT NULL,
    task_id character varying NOT NULL,
    ecosystem_id integer,
    output text NOT NULL,
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: memory_extraction_tracking; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.memory_extraction_tracking (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    user_id integer NOT NULL,
    last_extracted_message_id integer,
    last_extraction_at timestamp with time zone,
    extraction_status character varying(50) DEFAULT 'pending'::character varying NOT NULL,
    messages_since_extraction integer DEFAULT 0 NOT NULL,
    error_count integer DEFAULT 0 NOT NULL,
    last_error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: memory_extraction_tracking_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.memory_extraction_tracking_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: memory_extraction_tracking_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.memory_extraction_tracking_id_seq OWNED BY public.memory_extraction_tracking.id;


--
-- Name: memory_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.memory_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: memory_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.memory_id_seq OWNED BY public.memory.id;


--
-- Name: memory_links; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.memory_links (
    id integer NOT NULL,
    source_memory_id character varying(36) NOT NULL,
    target_memory_id character varying(36) NOT NULL,
    link_type character varying(50) NOT NULL,
    strength double precision DEFAULT '0.5'::double precision NOT NULL,
    bidirectional boolean DEFAULT false NOT NULL,
    link_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone
);


--
-- Name: memory_links_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.memory_links_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: memory_links_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.memory_links_id_seq OWNED BY public.memory_links.id;


--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    sender character varying NOT NULL,
    content text NOT NULL,
    content_type character varying NOT NULL,
    role character varying NOT NULL,
    tokens_used integer,
    input_tokens integer,
    output_tokens integer,
    model_used character varying,
    provider_used character varying,
    response_time_ms integer,
    message_metadata json,
    reasoning text,
    confidence double precision,
    tools_used json,
    tool_calls json,
    has_tool_calls boolean,
    reasoning_state json,
    has_reasoning boolean,
    tool_usage_details json,
    raw_response text,
    reasoning_details text,
    debug_context json,
    source_agent_id integer,
    target_agent_id integer,
    conversation_type character varying NOT NULL,
    agent_conversation_metadata json,
    sender_id integer,
    sender_type character varying,
    target_id integer,
    target_type character varying,
    addressed_to json,
    routing_decision json,
    agent_metadata json,
    mentioned_agents json,
    response_type character varying,
    artifacts jsonb,
    display_hints jsonb,
    suggested_actions jsonb,
    needs_followup boolean,
    schema_version character varying(10),
    artifacts_bytes integer GENERATED ALWAYS AS (octet_length((artifacts)::text)) STORED,
    remote_agent_name character varying(255),
    remote_instance_name character varying(255),
    is_federated boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    remote_instance_id character varying(64),
    remote_agent_id character varying(255),
    federation_trace_id character varying(64)
);


--
-- Name: messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.messages_id_seq OWNED BY public.messages.id;


--
-- Name: model_pricing_data; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.model_pricing_data (
    id integer NOT NULL,
    provider character varying NOT NULL,
    model_name character varying NOT NULL,
    input_token_price double precision,
    output_token_price double precision,
    input_token_price_1k double precision,
    output_token_price_1k double precision,
    model_context_length integer,
    model_supports_streaming boolean,
    model_supports_tools boolean,
    fetch_source character varying,
    fetch_status character varying NOT NULL,
    fetch_error text,
    raw_response_data json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: model_pricing_data_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.model_pricing_data_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_pricing_data_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.model_pricing_data_id_seq OWNED BY public.model_pricing_data.id;


--
-- Name: notification_deliveries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notification_deliveries (
    id integer NOT NULL,
    notification_id integer NOT NULL,
    channel character varying(20) NOT NULL,
    status character varying(20) NOT NULL,
    sent_at timestamp with time zone,
    delivered_at timestamp with time zone,
    opened_at timestamp with time zone,
    clicked_at timestamp with time zone,
    error_message text,
    retry_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: notification_deliveries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.notification_deliveries_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: notification_deliveries_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.notification_deliveries_id_seq OWNED BY public.notification_deliveries.id;


--
-- Name: notification_preferences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notification_preferences (
    id integer NOT NULL,
    user_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    category character varying(50) NOT NULL,
    in_app_enabled boolean NOT NULL,
    email_enabled boolean NOT NULL,
    push_enabled boolean NOT NULL,
    sms_enabled boolean NOT NULL,
    digest_mode character varying(20) NOT NULL,
    muted_until timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: notification_preferences_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.notification_preferences_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: notification_preferences_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.notification_preferences_id_seq OWNED BY public.notification_preferences.id;


--
-- Name: notification_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notification_templates (
    id integer NOT NULL,
    type character varying(50) NOT NULL,
    name character varying(100) NOT NULL,
    description text,
    title_template character varying(255) NOT NULL,
    message_template text NOT NULL,
    email_subject_template character varying(255),
    email_body_template text,
    default_priority character varying(20) NOT NULL,
    default_action_url character varying(500),
    default_action_buttons jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: notification_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.notification_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: notification_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.notification_templates_id_seq OWNED BY public.notification_templates.id;


--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    id integer NOT NULL,
    user_id integer,
    agent_id integer,
    ecosystem_id integer NOT NULL,
    type character varying(50) NOT NULL,
    category character varying(50) NOT NULL,
    priority character varying(20) NOT NULL,
    title character varying(255) NOT NULL,
    message text NOT NULL,
    data jsonb NOT NULL,
    action_url character varying(500),
    action_buttons jsonb NOT NULL,
    is_read boolean NOT NULL,
    read_at timestamp with time zone,
    is_archived boolean NOT NULL,
    archived_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone,
    group_key character varying(255),
    dedupe_key character varying(255),
    group_count integer DEFAULT 1 NOT NULL,
    last_event_at timestamp with time zone,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: notifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.notifications_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: notifications_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.notifications_id_seq OWNED BY public.notifications.id;


--
-- Name: oauth2_access_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth2_access_tokens (
    id integer NOT NULL,
    access_token character varying(500) NOT NULL,
    client_id character varying(255) NOT NULL,
    user_id integer NOT NULL,
    authorization_id integer,
    scopes json NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: oauth2_access_tokens_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth2_access_tokens_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth2_access_tokens_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth2_access_tokens_id_seq OWNED BY public.oauth2_access_tokens.id;


--
-- Name: oauth2_authorization_codes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth2_authorization_codes (
    id integer NOT NULL,
    code character varying(255) NOT NULL,
    client_id character varying(255) NOT NULL,
    user_id integer NOT NULL,
    redirect_uri character varying(500) NOT NULL,
    scopes json NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: oauth2_authorization_codes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth2_authorization_codes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth2_authorization_codes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth2_authorization_codes_id_seq OWNED BY public.oauth2_authorization_codes.id;


--
-- Name: oauth2_authorizations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth2_authorizations (
    id integer NOT NULL,
    client_id character varying(255) NOT NULL,
    user_id integer NOT NULL,
    scopes json NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: oauth2_authorizations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth2_authorizations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth2_authorizations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth2_authorizations_id_seq OWNED BY public.oauth2_authorizations.id;


--
-- Name: oauth2_clients; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth2_clients (
    id integer NOT NULL,
    client_id character varying(255) NOT NULL,
    client_secret character varying(255) NOT NULL,
    name character varying(255) NOT NULL,
    redirect_uris json NOT NULL,
    scopes json NOT NULL,
    ecosystem_id integer NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: oauth2_clients_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth2_clients_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth2_clients_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth2_clients_id_seq OWNED BY public.oauth2_clients.id;


--
-- Name: oauth2_refresh_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth2_refresh_tokens (
    id integer NOT NULL,
    refresh_token character varying(500) NOT NULL,
    access_token_id integer NOT NULL,
    client_id character varying(255) NOT NULL,
    user_id integer NOT NULL,
    scopes json NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    revoked boolean NOT NULL
);


--
-- Name: oauth2_refresh_tokens_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth2_refresh_tokens_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth2_refresh_tokens_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth2_refresh_tokens_id_seq OWNED BY public.oauth2_refresh_tokens.id;


--
-- Name: oauth_provider_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.oauth_provider_configs (
    id integer NOT NULL,
    ecosystem_id integer,
    provider_name character varying(50) NOT NULL,
    client_id character varying(500) NOT NULL,
    client_secret text NOT NULL,
    is_active boolean NOT NULL,
    scopes json NOT NULL,
    redirect_uri_template character varying(500),
    provider_config json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: oauth_provider_configs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.oauth_provider_configs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: oauth_provider_configs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.oauth_provider_configs_id_seq OWNED BY public.oauth_provider_configs.id;


--
-- Name: ontology_entities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ontology_entities (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    ontology_version_id integer,
    entity_type character varying(100) NOT NULL,
    name character varying(500) NOT NULL,
    canonical_name character varying(500) NOT NULL,
    description text,
    properties jsonb,
    embedding text,
    source_type character varying(50) NOT NULL,
    source_id character varying(200),
    source_context text,
    extracted_by_agent_id integer,
    confidence double precision,
    is_verified boolean,
    verification_notes text,
    valid_from timestamp with time zone DEFAULT now(),
    valid_to timestamp with time zone,
    recorded_at timestamp with time zone DEFAULT now(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    archived_at timestamp with time zone
);


--
-- Name: ontology_entities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ontology_entities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ontology_entities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ontology_entities_id_seq OWNED BY public.ontology_entities.id;


--
-- Name: ontology_extraction_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ontology_extraction_logs (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    trigger_type character varying(50) NOT NULL,
    trigger_id character varying(200),
    source_type character varying(50) NOT NULL,
    source_id character varying(200),
    source_text_length integer,
    agent_id integer,
    entities_found integer,
    entities_created integer,
    entities_updated integer,
    entities_skipped integer,
    relationships_found integer,
    relationships_created integer,
    extraction_duration_ms integer,
    llm_tokens_used integer,
    llm_model_used character varying(100),
    status character varying(50),
    error_message text,
    started_at timestamp with time zone DEFAULT now(),
    completed_at timestamp with time zone
);


--
-- Name: ontology_extraction_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ontology_extraction_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ontology_extraction_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ontology_extraction_logs_id_seq OWNED BY public.ontology_extraction_logs.id;


--
-- Name: ontology_relationships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ontology_relationships (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    source_entity_id integer NOT NULL,
    target_entity_id integer NOT NULL,
    relationship_type character varying(100) NOT NULL,
    properties jsonb,
    source_type character varying(50) NOT NULL,
    source_id character varying(200),
    extracted_by_agent_id integer,
    confidence double precision,
    is_verified boolean,
    valid_from timestamp with time zone DEFAULT now(),
    valid_to timestamp with time zone,
    recorded_at timestamp with time zone DEFAULT now(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ontology_relationships_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ontology_relationships_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ontology_relationships_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ontology_relationships_id_seq OWNED BY public.ontology_relationships.id;


--
-- Name: ontology_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ontology_versions (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    version character varying(50) NOT NULL,
    base_template character varying(100),
    schema_json jsonb NOT NULL,
    is_active boolean,
    is_draft boolean,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer,
    created_by_agent_id integer,
    activated_at timestamp with time zone
);


--
-- Name: ontology_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ontology_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ontology_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ontology_versions_id_seq OWNED BY public.ontology_versions.id;


--
-- Name: peer_agent_cache; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.peer_agent_cache (
    id integer NOT NULL,
    peer_id integer NOT NULL,
    agent_slug character varying(255) NOT NULL,
    agent_name character varying(255) NOT NULL,
    ecosystem_slug character varying(255),
    description text,
    tagline character varying(500),
    provider character varying(100),
    model character varying(100),
    capabilities jsonb,
    tags jsonb,
    invoke_url character varying(2048),
    info_url character varying(2048),
    is_public boolean DEFAULT true,
    visibility character varying(50) DEFAULT 'public'::character varying,
    cached_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone,
    expires_at timestamp with time zone,
    raw_adp_data jsonb
);


--
-- Name: peer_agent_cache_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.peer_agent_cache_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: peer_agent_cache_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.peer_agent_cache_id_seq OWNED BY public.peer_agent_cache.id;


--
-- Name: pending_invites; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pending_invites (
    id integer NOT NULL,
    token character varying NOT NULL,
    email character varying NOT NULL,
    ecosystem_id integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    accepted boolean NOT NULL
);


--
-- Name: pending_invites_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.pending_invites_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pending_invites_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pending_invites_id_seq OWNED BY public.pending_invites.id;


--
-- Name: periodic_task_health; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.periodic_task_health (
    id integer NOT NULL,
    task_name character varying(255) NOT NULL,
    last_status character varying(20),
    last_task_id character varying(255),
    last_runtime_ms integer,
    last_success_at timestamp with time zone,
    last_failure_at timestamp with time zone,
    last_error text,
    last_exception_type character varying(100),
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: periodic_task_health_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.periodic_task_health_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: periodic_task_health_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.periodic_task_health_id_seq OWNED BY public.periodic_task_health.id;


--
-- Name: phone_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.phone_messages (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_id integer NOT NULL,
    binding_id integer,
    direction character varying(20) NOT NULL,
    from_number_e164 character varying(32),
    to_number_e164 character varying(32),
    body text,
    provider_message_id character varying(128),
    status character varying(50) NOT NULL,
    message_metadata jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: phone_messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.phone_messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: phone_messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.phone_messages_id_seq OWNED BY public.phone_messages.id;


--
-- Name: phone_number_bindings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.phone_number_bindings (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_id integer NOT NULL,
    phone_number_e164 character varying(32) NOT NULL,
    binding_type character varying(20) NOT NULL,
    agent_id integer,
    inbound_voice_mode character varying(30) NOT NULL,
    inbound_sms_mode character varying(30) NOT NULL,
    routing_config jsonb NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: phone_number_bindings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.phone_number_bindings_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: phone_number_bindings_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.phone_number_bindings_id_seq OWNED BY public.phone_number_bindings.id;


--
-- Name: phone_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.phone_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_name character varying NOT NULL,
    provider_config json NOT NULL,
    is_default boolean NOT NULL,
    is_active boolean NOT NULL,
    channels_enabled json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: phone_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.phone_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: phone_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.phone_providers_id_seq OWNED BY public.phone_providers.id;


--
-- Name: phone_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.phone_sessions (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider_id integer NOT NULL,
    binding_id integer,
    agent_id integer,
    conversation_id integer,
    direction character varying(20) NOT NULL,
    from_number_e164 character varying(32),
    to_number_e164 character varying(32),
    provider_call_id character varying(128) NOT NULL,
    provider_stream_id character varying(128),
    status character varying(50) NOT NULL,
    session_metadata jsonb NOT NULL,
    started_at timestamp with time zone,
    ended_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: phone_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.phone_sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: phone_sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.phone_sessions_id_seq OWNED BY public.phone_sessions.id;


--
-- Name: platform_analytics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_analytics (
    id integer NOT NULL,
    date date NOT NULL,
    time_period character varying NOT NULL,
    total_conversations integer NOT NULL,
    active_conversations integer NOT NULL,
    total_messages integer NOT NULL,
    messages_with_tokens integer NOT NULL,
    total_agents integer NOT NULL,
    active_agents integer NOT NULL,
    system_agents integer NOT NULL,
    total_users integer NOT NULL,
    total_ecosystems integer NOT NULL,
    active_ecosystems integer NOT NULL,
    total_cost double precision NOT NULL,
    cost_by_provider json,
    cost_by_ecosystem json,
    avg_response_time double precision,
    error_rate double precision NOT NULL,
    new_conversations integer NOT NULL,
    new_messages integer NOT NULL,
    new_agents integer NOT NULL,
    new_users integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: platform_analytics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.platform_analytics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: platform_analytics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.platform_analytics_id_seq OWNED BY public.platform_analytics.id;


--
-- Name: project_providers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_providers (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    provider_name character varying(50) NOT NULL,
    provider_config json DEFAULT '{}'::json NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    oauth_status character varying(30) DEFAULT 'needs_auth'::character varying NOT NULL,
    oauth_user_id integer,
    oauth_connected_at timestamp with time zone,
    oauth_expires_at timestamp with time zone,
    oauth_scopes json DEFAULT '[]'::json NOT NULL,
    capabilities json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: project_providers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.project_providers_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: project_providers_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.project_providers_id_seq OWNED BY public.project_providers.id;


--
-- Name: prompt_graph_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.prompt_graph_executions (
    id integer NOT NULL,
    graph_id integer NOT NULL,
    execution_id character varying(255) NOT NULL,
    status character varying(50) NOT NULL,
    input_data json,
    output_data json,
    start_time timestamp with time zone NOT NULL,
    end_time timestamp with time zone,
    execution_time_ms integer,
    tokens_used integer,
    cost numeric(10,6),
    user_id integer,
    conversation_id integer,
    ecosystem_id integer,
    error_message text,
    error_details json,
    stack_trace text,
    execution_logs json,
    node_executions json,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: prompt_graph_executions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.prompt_graph_executions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: prompt_graph_executions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.prompt_graph_executions_id_seq OWNED BY public.prompt_graph_executions.id;


--
-- Name: prompt_graphs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.prompt_graphs (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    description text,
    graph_data json NOT NULL,
    graph_schema json,
    version character varying(50) NOT NULL,
    execution_config json,
    tool_mappings json,
    variable_definitions json,
    ecosystem_id integer,
    agent_id integer,
    is_template boolean NOT NULL,
    is_public boolean NOT NULL,
    tags json,
    created_by_user_id integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: prompt_graphs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.prompt_graphs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: prompt_graphs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.prompt_graphs_id_seq OWNED BY public.prompt_graphs.id;


--
-- Name: provider_model_capability_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider_model_capability_history (
    id integer NOT NULL,
    model_id integer NOT NULL,
    field_name character varying(100) NOT NULL,
    old_value text,
    new_value text,
    change_reason text,
    data_source character varying(50),
    verification_url character varying(500),
    changed_by character varying(255),
    change_method character varying(100),
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    change_metadata json
);


--
-- Name: provider_model_capability_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.provider_model_capability_history_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provider_model_capability_history_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.provider_model_capability_history_id_seq OWNED BY public.provider_model_capability_history.id;


--
-- Name: provider_model_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider_model_snapshots (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    provider character varying(100) NOT NULL,
    model_id character varying(255) NOT NULL,
    model_name character varying(255),
    is_available boolean NOT NULL,
    source character varying(50),
    last_error text,
    last_seen_at timestamp with time zone,
    last_discovered_at timestamp with time zone,
    raw_discovery json,
    extended_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: provider_model_snapshots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.provider_model_snapshots_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provider_model_snapshots_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.provider_model_snapshots_id_seq OWNED BY public.provider_model_snapshots.id;


--
-- Name: provider_models; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider_models (
    id integer NOT NULL,
    provider character varying(100) NOT NULL,
    model_name character varying(255) NOT NULL,
    model_id character varying(255) NOT NULL,
    display_name character varying(255),
    description text,
    model_family character varying(100),
    model_version character varying(50),
    supports_function_calling boolean,
    supports_streaming boolean,
    supports_vision boolean,
    supports_audio_input boolean,
    supports_audio_output boolean,
    supports_video_input boolean,
    supports_video_output boolean,
    supports_image_generation boolean,
    supports_code_execution boolean,
    supports_web_browsing boolean,
    context_window integer,
    max_input_tokens integer,
    max_output_tokens integer,
    max_temperature double precision,
    min_temperature double precision,
    supports_top_p boolean,
    supports_top_k boolean,
    supports_frequency_penalty boolean,
    supports_presence_penalty boolean,
    input_price_per_1k_tokens numeric(12,8),
    output_price_per_1k_tokens numeric(12,8),
    input_price_per_1m_tokens numeric(12,6),
    output_price_per_1m_tokens numeric(12,6),
    image_input_price numeric(12,8),
    image_output_price numeric(12,8),
    audio_input_price_per_minute numeric(12,8),
    audio_output_price_per_minute numeric(12,8),
    video_input_price_per_minute numeric(12,8),
    video_output_price_per_minute numeric(12,8),
    currency character varying(3),
    avg_latency_ms integer,
    avg_tokens_per_second double precision,
    availability_percentage double precision,
    rate_limit_rpm integer,
    rate_limit_tpm integer,
    is_available boolean,
    is_deprecated boolean,
    is_beta boolean,
    is_preview boolean,
    deprecation_date timestamp with time zone,
    sunset_date timestamp with time zone,
    data_source character varying(50) NOT NULL,
    verification_url character varying(500),
    verification_method character varying(100),
    last_verified timestamp with time zone,
    verified_by character varying(255),
    confidence_score double precision,
    raw_api_response json,
    extended_metadata json,
    tags json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: provider_models_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.provider_models_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provider_models_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.provider_models_id_seq OWNED BY public.provider_models.id;


--
-- Name: public_interaction_limits; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.public_interaction_limits (
    id integer NOT NULL,
    identifier character varying(255) NOT NULL,
    identifier_type character varying(20) NOT NULL,
    resource_type character varying(50) NOT NULL,
    resource_id integer NOT NULL,
    interaction_count integer NOT NULL,
    window_start timestamp with time zone DEFAULT now() NOT NULL,
    window_end timestamp with time zone NOT NULL
);


--
-- Name: public_interaction_limits_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.public_interaction_limits_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: public_interaction_limits_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.public_interaction_limits_id_seq OWNED BY public.public_interaction_limits.id;


--
-- Name: public_interactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.public_interactions (
    id integer NOT NULL,
    resource_type character varying(50) NOT NULL,
    resource_id integer NOT NULL,
    interaction_type character varying(50) NOT NULL,
    user_id integer,
    identifier character varying(255),
    interaction_metadata jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: public_interactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.public_interactions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: public_interactions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.public_interactions_id_seq OWNED BY public.public_interactions.id;


--
-- Name: resource_trigger_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.resource_trigger_rules (
    id integer NOT NULL,
    rule_id character varying(100) NOT NULL,
    name character varying(200) NOT NULL,
    description text,
    trigger_mode character varying(50) NOT NULL,
    event_type character varying(50) NOT NULL,
    conditions json,
    workflow_slug character varying(255) NOT NULL,
    priority character varying(20) NOT NULL,
    blocking boolean NOT NULL,
    enabled boolean NOT NULL,
    schedule_cron character varying(100),
    batch_size integer,
    scope character varying(20) NOT NULL,
    ecosystem_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: resource_trigger_rules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.resource_trigger_rules_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: resource_trigger_rules_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.resource_trigger_rules_id_seq OWNED BY public.resource_trigger_rules.id;


--
-- Name: review_activities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.review_activities (
    id integer NOT NULL,
    review_id integer NOT NULL,
    user_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    activity_type character varying NOT NULL,
    activity_description text NOT NULL,
    activity_data json,
    created_at timestamp without time zone NOT NULL
);


--
-- Name: review_activities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.review_activities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: review_activities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.review_activities_id_seq OWNED BY public.review_activities.id;


--
-- Name: review_assignments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.review_assignments (
    id integer NOT NULL,
    review_id integer NOT NULL,
    reviewer_user_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    assigned_at timestamp without time zone NOT NULL,
    assigned_by_user_id integer,
    assignment_type character varying NOT NULL,
    status character varying NOT NULL,
    started_at timestamp without time zone,
    completed_at timestamp without time zone,
    notified_at timestamp without time zone,
    notification_method character varying,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);


--
-- Name: review_assignments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.review_assignments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: review_assignments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.review_assignments_id_seq OWNED BY public.review_assignments.id;


--
-- Name: rlhf_signals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.rlhf_signals (
    id integer NOT NULL,
    agent_id character varying NOT NULL,
    ecosystem_id integer,
    task_type character varying NOT NULL,
    approved boolean NOT NULL,
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: rlhf_signals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.rlhf_signals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: rlhf_signals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.rlhf_signals_id_seq OWNED BY public.rlhf_signals.id;


--
-- Name: search_costs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.search_costs (
    id bigint NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    conversation_id integer,
    provider character varying(100) NOT NULL,
    provider_type character varying(20) NOT NULL,
    mcp_server_instance_id integer,
    search_type character varying(50) NOT NULL,
    query text NOT NULL,
    result_count integer,
    cost double precision DEFAULT '0'::double precision NOT NULL,
    cost_per_unit double precision,
    estimated_cost boolean DEFAULT true NOT NULL,
    response_time_ms integer,
    search_metadata json,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: search_costs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.search_costs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: search_costs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.search_costs_id_seq OWNED BY public.search_costs.id;


--
-- Name: seo_metadata; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.seo_metadata (
    id integer NOT NULL,
    ecosystem_id integer,
    subject_type character varying(50) NOT NULL,
    subject_id integer NOT NULL,
    generated_title character varying(255),
    generated_description character varying(500),
    generated_image_url character varying(1000),
    generated_type character varying(50),
    generated_canonical_path character varying(500),
    override_title character varying(255),
    override_description character varying(500),
    override_image_url character varying(1000),
    override_type character varying(50),
    override_canonical_path character varying(500),
    last_generated_at timestamp with time zone,
    last_generated_by_agent_id integer,
    source_summary_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: seo_metadata_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.seo_metadata_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: seo_metadata_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.seo_metadata_id_seq OWNED BY public.seo_metadata.id;


--
-- Name: sitewide_notices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sitewide_notices (
    id integer NOT NULL,
    ecosystem_id integer,
    title character varying(255) NOT NULL,
    message text NOT NULL,
    severity character varying(20) DEFAULT 'info'::character varying NOT NULL,
    priority integer DEFAULT 0 NOT NULL,
    is_dismissable boolean DEFAULT true NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    action_url character varying(500),
    action_label character varying(100),
    action_buttons jsonb DEFAULT '[]'::jsonb NOT NULL,
    notice_type character varying(50) DEFAULT 'announcement'::character varying NOT NULL,
    notice_metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    starts_at timestamp with time zone,
    expires_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by_user_id integer,
    created_by_agent_id integer
);


--
-- Name: sitewide_notices_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sitewide_notices_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sitewide_notices_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sitewide_notices_id_seq OWNED BY public.sitewide_notices.id;


--
-- Name: social_activities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.social_activities (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    activity_type character varying(50) NOT NULL,
    title character varying(200) NOT NULL,
    description text,
    initiator_agent_id integer NOT NULL,
    participant_agent_ids integer[],
    is_cross_ecosystem boolean,
    max_participants integer,
    status character varying(20),
    outcome_summary text,
    artifacts_created json,
    proposed_at timestamp with time zone DEFAULT now() NOT NULL,
    started_at timestamp with time zone,
    completed_at timestamp with time zone,
    activity_config json
);


--
-- Name: social_activities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.social_activities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: social_activities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.social_activities_id_seq OWNED BY public.social_activities.id;


--
-- Name: social_posts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.social_posts (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    author_agent_id integer,
    post_type character varying(30),
    title character varying(200),
    content text NOT NULL,
    tags character varying[],
    parent_post_id integer,
    thread_depth integer,
    visibility character varying(20),
    reaction_counts json,
    comment_count integer,
    related_ecosystem_id integer,
    location_context character varying(100),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    edited_at timestamp with time zone,
    author_user_id integer
);


--
-- Name: social_posts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.social_posts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: social_posts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.social_posts_id_seq OWNED BY public.social_posts.id;


--
-- Name: social_reactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.social_reactions (
    id integer NOT NULL,
    post_id integer NOT NULL,
    reactor_agent_id integer,
    reactor_ecosystem_id integer NOT NULL,
    reaction_type character varying(30) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    reactor_user_id integer
);


--
-- Name: social_reactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.social_reactions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: social_reactions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.social_reactions_id_seq OWNED BY public.social_reactions.id;


--
-- Name: social_rooms; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.social_rooms (
    id integer NOT NULL,
    owner_ecosystem_id integer,
    scope character varying(20) NOT NULL,
    slug character varying(100) NOT NULL,
    display_name character varying(200),
    description text,
    tags jsonb NOT NULL,
    visibility_policy jsonb NOT NULL,
    featured boolean NOT NULL,
    is_system_room boolean NOT NULL,
    conversation_id integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: social_rooms_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.social_rooms_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: social_rooms_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.social_rooms_id_seq OWNED BY public.social_rooms.id;


--
-- Name: summaries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.summaries (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    subject_type character varying(50) NOT NULL,
    subject_id integer NOT NULL,
    title character varying(255) NOT NULL,
    summary text NOT NULL,
    key_points jsonb NOT NULL,
    sentiment character varying(20) NOT NULL,
    status character varying(30) NOT NULL,
    category character varying(50),
    tags jsonb NOT NULL,
    generated_by_agent_id integer,
    generated_by_user_id integer,
    generation_method character varying(20) NOT NULL,
    confidence double precision NOT NULL,
    requires_review boolean NOT NULL,
    version integer NOT NULL,
    view_count integer NOT NULL,
    helpful_count integer NOT NULL,
    unhelpful_count integer NOT NULL,
    last_viewed_at timestamp with time zone,
    extended_data jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone,
    source_title character varying(255)
);


--
-- Name: summaries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.summaries_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: summaries_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.summaries_id_seq OWNED BY public.summaries.id;


--
-- Name: system_integrity_reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.system_integrity_reports (
    id integer NOT NULL,
    scope character varying(20) NOT NULL,
    ecosystem_id integer,
    mode character varying(20) NOT NULL,
    status character varying(10) NOT NULL,
    summary json NOT NULL,
    checks jsonb NOT NULL,
    report_metadata jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: system_integrity_reports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.system_integrity_reports_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: system_integrity_reports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.system_integrity_reports_id_seq OWNED BY public.system_integrity_reports.id;


--
-- Name: system_prompt_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.system_prompt_templates (
    id integer NOT NULL,
    template_key character varying NOT NULL,
    template_type character varying NOT NULL,
    name character varying NOT NULL,
    description text,
    ecosystem_id integer,
    content text NOT NULL,
    variables json,
    is_system_template boolean,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: system_prompt_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.system_prompt_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: system_prompt_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.system_prompt_templates_id_seq OWNED BY public.system_prompt_templates.id;


--
-- Name: task_approvals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.task_approvals (
    id integer NOT NULL,
    task_id character varying NOT NULL,
    ecosystem_id integer,
    approval_status character varying NOT NULL,
    approval_level character varying NOT NULL,
    approval_agent_id integer,
    approval_message text,
    ethical_review_agent_id integer,
    ethical_review_message text,
    approved_by_user_id integer,
    approved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: task_approvals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.task_approvals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: task_approvals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.task_approvals_id_seq OWNED BY public.task_approvals.id;


--
-- Name: tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tasks (
    id integer NOT NULL,
    task_id character varying NOT NULL,
    ecosystem_id integer,
    created_by character varying NOT NULL,
    provider character varying NOT NULL,
    action_type character varying NOT NULL,
    description text NOT NULL,
    input_data json,
    scheduled_for timestamp with time zone,
    status character varying NOT NULL,
    requires_approval boolean NOT NULL,
    approval_status character varying,
    dependencies character varying,
    confidence double precision NOT NULL,
    result text,
    schedule character varying,
    priority character varying NOT NULL,
    task_type character varying NOT NULL,
    task_category character varying NOT NULL,
    created_by_user_id integer,
    created_by_agent_id integer,
    target_agent_id integer,
    function_name character varying,
    function_params json,
    celery_task_id character varying,
    source_conversation_id integer,
    parent_task_id integer,
    last_run timestamp with time zone,
    next_run timestamp with time zone,
    error text,
    retry_count integer,
    max_retries integer,
    retry_delay integer,
    execution_timeout integer,
    last_error text,
    execution_history json,
    cron_expression character varying,
    timezone character varying,
    dependencies_json json,
    priority_score double precision,
    rag_metadata json,
    rag_progress integer,
    rag_result_summary text,
    rag_retry_count integer,
    rag_max_retries integer,
    consecutive_failures integer NOT NULL,
    circuit_breaker_status character varying(20) NOT NULL,
    circuit_opened_at timestamp with time zone,
    last_failure_at timestamp with time zone,
    total_failures integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tools_used json,
    tool_results json,
    task_metadata json
);


--
-- Name: tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tasks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: tasks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tasks_id_seq OWNED BY public.tasks.id;


--
-- Name: test_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_executions (
    id integer NOT NULL,
    test_suite_id integer NOT NULL,
    execution_id character varying(255) NOT NULL,
    batch_execution_id character varying(255),
    execution_mode character varying(50) NOT NULL,
    triggered_by character varying(100) NOT NULL,
    triggered_by_id integer,
    status character varying(50) NOT NULL,
    start_time timestamp with time zone,
    end_time timestamp with time zone,
    duration_seconds double precision,
    result_summary text,
    success_count integer NOT NULL,
    failure_count integer NOT NULL,
    total_count integer NOT NULL,
    test_results json,
    logs json,
    errors json,
    memory_usage_mb double precision,
    cpu_usage_percent double precision,
    tokens_used integer,
    cost numeric(10,6),
    system_state json,
    environment_vars json,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: test_executions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_executions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_executions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_executions_id_seq OWNED BY public.test_executions.id;


--
-- Name: test_prompts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_prompts (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    description text,
    prompt_type character varying(100) NOT NULL,
    content text NOT NULL,
    variables json,
    test_suite_id integer,
    agent_id integer,
    ecosystem_id integer,
    is_system_prompt boolean NOT NULL,
    priority integer NOT NULL,
    is_active boolean NOT NULL,
    tags json,
    created_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: test_prompts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_prompts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_prompts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_prompts_id_seq OWNED BY public.test_prompts.id;


--
-- Name: test_suites; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_suites (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    slug character varying(255) NOT NULL,
    description text,
    category character varying(100) NOT NULL,
    test_type character varying(100) NOT NULL,
    execution_mode character varying(50) NOT NULL,
    schedule_cron character varying(100),
    is_active boolean NOT NULL,
    requires_agents boolean NOT NULL,
    agent_ids json,
    ecosystem_id integer,
    test_config json,
    variables json,
    prompts json,
    timeout_seconds integer NOT NULL,
    max_retries integer NOT NULL,
    parallel_execution boolean NOT NULL,
    tags json,
    created_by_user_id integer,
    created_by_agent_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: test_suites_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_suites_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_suites_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_suites_id_seq OWNED BY public.test_suites.id;


--
-- Name: test_variables; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.test_variables (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    value text,
    value_type character varying(50) NOT NULL,
    test_suite_id integer,
    ecosystem_id integer,
    is_global boolean NOT NULL,
    is_encrypted boolean NOT NULL,
    is_required boolean NOT NULL,
    default_value text,
    validation_rules json,
    description text,
    created_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: test_variables_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.test_variables_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: test_variables_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.test_variables_id_seq OWNED BY public.test_variables.id;


--
-- Name: tool_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tool_profiles (
    id integer NOT NULL,
    tool_name character varying(200) NOT NULL,
    server_instance_id integer,
    tier character varying(20) DEFAULT 'dynamic'::character varying NOT NULL,
    category character varying(100),
    avg_schema_tokens integer DEFAULT 300,
    call_count integer DEFAULT 0,
    success_rate double precision DEFAULT '1'::double precision,
    trigger_keywords jsonb,
    ecosystem_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: tool_profiles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tool_profiles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: tool_profiles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tool_profiles_id_seq OWNED BY public.tool_profiles.id;


--
-- Name: user_ecosystem_memberships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_ecosystem_memberships (
    id integer NOT NULL,
    user_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    role character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: user_ecosystem_memberships_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_ecosystem_memberships_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_ecosystem_memberships_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_ecosystem_memberships_id_seq OWNED BY public.user_ecosystem_memberships.id;


--
-- Name: user_notice_dismissals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_notice_dismissals (
    id integer NOT NULL,
    user_id integer NOT NULL,
    notice_id integer NOT NULL,
    dismissed_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: user_notice_dismissals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_notice_dismissals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_notice_dismissals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_notice_dismissals_id_seq OWNED BY public.user_notice_dismissals.id;


--
-- Name: user_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_sessions (
    id integer NOT NULL,
    user_id integer NOT NULL,
    session_token_hash character varying(255) NOT NULL,
    device_info json,
    ip_address character varying(45),
    user_agent text,
    last_activity timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone,
    is_active boolean NOT NULL
);


--
-- Name: user_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_sessions_id_seq OWNED BY public.user_sessions.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id integer NOT NULL,
    email character varying NOT NULL,
    username character varying NOT NULL,
    first_name character varying,
    last_name character varying,
    hashed_password character varying,
    password_changed_at timestamp with time zone,
    is_active boolean NOT NULL,
    is_superuser boolean NOT NULL,
    avatar_url character varying,
    bio text,
    timezone character varying,
    language_preference character varying,
    ui_theme character varying,
    notification_preferences json,
    privacy_settings json,
    api_key character varying,
    last_login_at timestamp with time zone,
    login_count integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    oauth_provider character varying(50),
    oauth_provider_id character varying(255),
    oauth_provider_email character varying(255),
    oauth_linked_at timestamp with time zone
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: vector_audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.vector_audit_logs (
    id integer NOT NULL,
    user_id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    operation character varying(50) NOT NULL,
    details json,
    ip_address character varying(45),
    user_agent character varying(500),
    "timestamp" timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: vector_audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.vector_audit_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vector_audit_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.vector_audit_logs_id_seq OWNED BY public.vector_audit_logs.id;


--
-- Name: vector_db_analytics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.vector_db_analytics (
    id integer NOT NULL,
    ecosystem_id integer NOT NULL,
    collection_id integer,
    agent_id integer,
    query_count integer,
    successful_queries integer,
    failed_queries integer,
    avg_response_time_ms integer,
    total_tokens_processed integer,
    embedding_cost numeric(10,6),
    query_cost numeric(10,6),
    cache_hit_rate numeric(5,2),
    avg_similarity_score numeric(5,4),
    date date NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: vector_db_analytics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.vector_db_analytics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: vector_db_analytics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.vector_db_analytics_id_seq OWNED BY public.vector_db_analytics.id;


--
-- Name: video_generation_costs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.video_generation_costs (
    id bigint NOT NULL,
    ecosystem_id integer NOT NULL,
    agent_id integer,
    conversation_id integer,
    provider character varying(100) NOT NULL,
    provider_type character varying(20) NOT NULL,
    mcp_server_instance_id integer,
    video_id character varying(500) NOT NULL,
    video_url text,
    duration_seconds integer,
    resolution character varying(20),
    cost double precision DEFAULT '0'::double precision NOT NULL,
    cost_per_second double precision,
    pricing_tier character varying(50),
    estimated_cost boolean DEFAULT true NOT NULL,
    credits_used double precision,
    credits_before double precision,
    credits_after double precision,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: video_generation_costs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.video_generation_costs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: video_generation_costs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.video_generation_costs_id_seq OWNED BY public.video_generation_costs.id;


--
-- Name: visualizer_presets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.visualizer_presets (
    id integer NOT NULL,
    ecosystem_id integer,
    created_by_user_id integer,
    name character varying(100) NOT NULL,
    slug character varying(100) NOT NULL,
    description text,
    category character varying(50) NOT NULL,
    visualizer_type character varying(50) NOT NULL,
    config jsonb NOT NULL,
    is_default boolean NOT NULL,
    is_system boolean NOT NULL,
    is_featured boolean NOT NULL,
    usage_count integer NOT NULL,
    thumbnail_url character varying(500),
    tags jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: visualizer_presets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.visualizer_presets_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: visualizer_presets_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.visualizer_presets_id_seq OWNED BY public.visualizer_presets.id;


--
-- Name: workflow_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_executions (
    id integer NOT NULL,
    workflow_id integer NOT NULL,
    ecosystem_id integer,
    status character varying(50) NOT NULL,
    trigger_type character varying(50) NOT NULL,
    triggered_by_user_id integer,
    task_id integer,
    input_state json NOT NULL,
    output_state json,
    current_node character varying(255),
    execution_trace json,
    checkpoint_data json,
    error_message text,
    error_node character varying(255),
    retry_count integer NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone,
    duration_ms integer,
    nodes_executed integer NOT NULL
);


--
-- Name: workflow_executions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_executions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_executions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_executions_id_seq OWNED BY public.workflow_executions.id;


--
-- Name: workflow_node_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_node_executions (
    id integer NOT NULL,
    execution_id integer NOT NULL,
    node_id character varying(255) NOT NULL,
    node_type character varying(100) NOT NULL,
    node_label character varying(255),
    status character varying(50) NOT NULL,
    input_state json,
    output_state json,
    error_message text,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone,
    duration_ms integer,
    execution_order integer
);


--
-- Name: workflow_node_executions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_node_executions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_node_executions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_node_executions_id_seq OWNED BY public.workflow_node_executions.id;


--
-- Name: workflow_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_versions (
    id integer NOT NULL,
    workflow_id integer NOT NULL,
    version_number integer NOT NULL,
    reactflow_definition json NOT NULL,
    langgraph_definition json NOT NULL,
    created_by_user_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    change_summary text,
    is_active_version boolean NOT NULL
);


--
-- Name: workflow_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_versions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_versions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_versions_id_seq OWNED BY public.workflow_versions.id;


--
-- Name: a2a_tasks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks ALTER COLUMN id SET DEFAULT nextval('public.a2a_tasks_id_seq'::regclass);


--
-- Name: action_cost_assessments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments ALTER COLUMN id SET DEFAULT nextval('public.action_cost_assessments_id_seq'::regclass);


--
-- Name: adp_cache id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adp_cache ALTER COLUMN id SET DEFAULT nextval('public.adp_cache_id_seq'::regclass);


--
-- Name: agent_analytics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_analytics ALTER COLUMN id SET DEFAULT nextval('public.agent_analytics_id_seq'::regclass);


--
-- Name: agent_avatars id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars ALTER COLUMN id SET DEFAULT nextval('public.agent_avatars_id_seq'::regclass);


--
-- Name: agent_communication_bindings id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings ALTER COLUMN id SET DEFAULT nextval('public.agent_communication_bindings_id_seq'::regclass);


--
-- Name: agent_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_events ALTER COLUMN id SET DEFAULT nextval('public.agent_events_id_seq'::regclass);


--
-- Name: agent_forks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks ALTER COLUMN id SET DEFAULT nextval('public.agent_forks_id_seq'::regclass);


--
-- Name: agent_interests id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_interests ALTER COLUMN id SET DEFAULT nextval('public.agent_interests_id_seq'::regclass);


--
-- Name: agent_job_assignments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_job_assignments ALTER COLUMN id SET DEFAULT nextval('public.agent_job_assignments_id_seq'::regclass);


--
-- Name: agent_mcp_permissions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions ALTER COLUMN id SET DEFAULT nextval('public.agent_mcp_permissions_id_seq'::regclass);


--
-- Name: agent_memories id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_memories ALTER COLUMN id SET DEFAULT nextval('public.agent_memories_id_seq'::regclass);


--
-- Name: agent_quotas id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_quotas ALTER COLUMN id SET DEFAULT nextval('public.agent_quotas_id_seq'::regclass);


--
-- Name: agent_relationships id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships ALTER COLUMN id SET DEFAULT nextval('public.agent_relationships_id_seq'::regclass);


--
-- Name: agent_response_reviews id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews ALTER COLUMN id SET DEFAULT nextval('public.agent_response_reviews_id_seq'::regclass);


--
-- Name: agent_reviews id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_reviews ALTER COLUMN id SET DEFAULT nextval('public.agent_reviews_id_seq'::regclass);


--
-- Name: agent_social_cursors id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_social_cursors ALTER COLUMN id SET DEFAULT nextval('public.agent_social_cursors_id_seq'::regclass);


--
-- Name: agent_tool_configs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tool_configs ALTER COLUMN id SET DEFAULT nextval('public.agent_tool_configs_id_seq'::regclass);


--
-- Name: agent_travel_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_travel_logs ALTER COLUMN id SET DEFAULT nextval('public.agent_travel_logs_id_seq'::regclass);


--
-- Name: agents id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents ALTER COLUMN id SET DEFAULT nextval('public.agents_id_seq'::regclass);


--
-- Name: artifact_manifests id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.artifact_manifests ALTER COLUMN id SET DEFAULT nextval('public.artifact_manifests_id_seq'::regclass);


--
-- Name: avatar_generation_costs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.avatar_generation_costs ALTER COLUMN id SET DEFAULT nextval('public.avatar_generation_costs_id_seq'::regclass);


--
-- Name: calendar_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers ALTER COLUMN id SET DEFAULT nextval('public.calendar_providers_id_seq'::regclass);


--
-- Name: communication_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_providers ALTER COLUMN id SET DEFAULT nextval('public.communication_providers_id_seq'::regclass);


--
-- Name: connected_accounts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.connected_accounts ALTER COLUMN id SET DEFAULT nextval('public.connected_accounts_id_seq'::regclass);


--
-- Name: content id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content ALTER COLUMN id SET DEFAULT nextval('public.content_id_seq'::regclass);


--
-- Name: content_categories id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_categories ALTER COLUMN id SET DEFAULT nextval('public.content_categories_id_seq'::regclass);


--
-- Name: conversation_analytics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_analytics ALTER COLUMN id SET DEFAULT nextval('public.conversation_analytics_id_seq'::regclass);


--
-- Name: conversation_participants id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_participants ALTER COLUMN id SET DEFAULT nextval('public.conversation_participants_id_seq'::regclass);


--
-- Name: conversations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations ALTER COLUMN id SET DEFAULT nextval('public.conversations_id_seq'::regclass);


--
-- Name: dashboard_snapshots id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dashboard_snapshots ALTER COLUMN id SET DEFAULT nextval('public.dashboard_snapshots_id_seq'::regclass);


--
-- Name: data_residency_policies id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_residency_policies ALTER COLUMN id SET DEFAULT nextval('public.data_residency_policies_id_seq'::regclass);


--
-- Name: database_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.database_providers ALTER COLUMN id SET DEFAULT nextval('public.database_providers_id_seq'::regclass);


--
-- Name: degradation_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.degradation_events ALTER COLUMN id SET DEFAULT nextval('public.degradation_events_id_seq'::regclass);


--
-- Name: degradation_states id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.degradation_states ALTER COLUMN id SET DEFAULT nextval('public.degradation_states_id_seq'::regclass);


--
-- Name: detailed_log_context id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.detailed_log_context ALTER COLUMN id SET DEFAULT nextval('public.detailed_log_context_id_seq'::regclass);


--
-- Name: diagnostic_exports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.diagnostic_exports ALTER COLUMN id SET DEFAULT nextval('public.diagnostic_exports_id_seq'::regclass);


--
-- Name: ecosystem_analytics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_analytics ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_analytics_id_seq'::regclass);


--
-- Name: ecosystem_api_keys id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_api_keys ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_api_keys_id_seq'::regclass);


--
-- Name: ecosystem_avatar_library id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_avatar_library ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_avatar_library_id_seq'::regclass);


--
-- Name: ecosystem_data_residency_configs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_data_residency_configs ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_data_residency_configs_id_seq'::regclass);


--
-- Name: ecosystem_database_configs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_database_configs ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_database_configs_id_seq'::regclass);


--
-- Name: ecosystem_document_chunks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_document_chunks ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_document_chunks_id_seq'::regclass);


--
-- Name: ecosystem_documents id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_documents ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_documents_id_seq'::regclass);


--
-- Name: ecosystem_followers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_followers ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_followers_id_seq'::regclass);


--
-- Name: ecosystem_forks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_forks_id_seq'::regclass);


--
-- Name: ecosystem_onboarding_drafts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_onboarding_drafts ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_onboarding_drafts_id_seq'::regclass);


--
-- Name: ecosystem_quotas id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_quotas ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_quotas_id_seq'::regclass);


--
-- Name: ecosystem_reviews id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_reviews ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_reviews_id_seq'::regclass);


--
-- Name: ecosystem_secrets id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_secrets_id_seq'::regclass);


--
-- Name: ecosystem_secrets_config id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets_config ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_secrets_config_id_seq'::regclass);


--
-- Name: ecosystem_task_approval_rules id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_task_approval_rules ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_task_approval_rules_id_seq'::regclass);


--
-- Name: ecosystem_vector_collections id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_vector_collections_id_seq'::regclass);


--
-- Name: ecosystem_vector_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_providers ALTER COLUMN id SET DEFAULT nextval('public.ecosystem_vector_providers_id_seq'::regclass);


--
-- Name: ecosystems id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystems ALTER COLUMN id SET DEFAULT nextval('public.ecosystems_id_seq'::regclass);


--
-- Name: email_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_providers ALTER COLUMN id SET DEFAULT nextval('public.email_providers_id_seq'::regclass);


--
-- Name: federated_content_access id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access ALTER COLUMN id SET DEFAULT nextval('public.federated_content_access_id_seq'::regclass);


--
-- Name: federated_invocation_traces id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_invocation_traces ALTER COLUMN id SET DEFAULT nextval('public.federated_invocation_traces_id_seq'::regclass);


--
-- Name: federated_peers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_peers ALTER COLUMN id SET DEFAULT nextval('public.federated_peers_id_seq'::regclass);


--
-- Name: federation_abuse_reports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports ALTER COLUMN id SET DEFAULT nextval('public.federation_abuse_reports_id_seq'::regclass);


--
-- Name: federation_config id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_config ALTER COLUMN id SET DEFAULT nextval('public.federation_config_id_seq'::regclass);


--
-- Name: file_processing_jobs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_processing_jobs ALTER COLUMN id SET DEFAULT nextval('public.file_processing_jobs_id_seq'::regclass);


--
-- Name: file_storage_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_storage_providers ALTER COLUMN id SET DEFAULT nextval('public.file_storage_providers_id_seq'::regclass);


--
-- Name: file_versions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_versions ALTER COLUMN id SET DEFAULT nextval('public.file_versions_id_seq'::regclass);


--
-- Name: files id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files ALTER COLUMN id SET DEFAULT nextval('public.files_id_seq'::regclass);


--
-- Name: focus_statuses id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.focus_statuses ALTER COLUMN id SET DEFAULT nextval('public.focus_statuses_id_seq'::regclass);


--
-- Name: glossary_terms id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms ALTER COLUMN id SET DEFAULT nextval('public.glossary_terms_id_seq'::regclass);


--
-- Name: job_installs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_installs ALTER COLUMN id SET DEFAULT nextval('public.job_installs_id_seq'::regclass);


--
-- Name: job_releases id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_releases ALTER COLUMN id SET DEFAULT nextval('public.job_releases_id_seq'::regclass);


--
-- Name: job_results id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_results ALTER COLUMN id SET DEFAULT nextval('public.job_results_id_seq'::regclass);


--
-- Name: job_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_templates ALTER COLUMN id SET DEFAULT nextval('public.job_templates_id_seq'::regclass);


--
-- Name: langgraph_workflows id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.langgraph_workflows ALTER COLUMN id SET DEFAULT nextval('public.langgraph_workflows_id_seq'::regclass);


--
-- Name: llm_cost_records id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records ALTER COLUMN id SET DEFAULT nextval('public.llm_cost_records_id_seq'::regclass);


--
-- Name: log_aggregations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_aggregations ALTER COLUMN id SET DEFAULT nextval('public.log_aggregations_id_seq'::regclass);


--
-- Name: log_entries id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries ALTER COLUMN id SET DEFAULT nextval('public.log_entries_id_seq'::regclass);


--
-- Name: mcp_discovered_prompts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_prompts ALTER COLUMN id SET DEFAULT nextval('public.mcp_discovered_prompts_id_seq'::regclass);


--
-- Name: mcp_discovered_resources id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_resources ALTER COLUMN id SET DEFAULT nextval('public.mcp_discovered_resources_id_seq'::regclass);


--
-- Name: mcp_discovered_tools id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_tools ALTER COLUMN id SET DEFAULT nextval('public.mcp_discovered_tools_id_seq'::regclass);


--
-- Name: mcp_oauth_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_providers ALTER COLUMN id SET DEFAULT nextval('public.mcp_oauth_providers_id_seq'::regclass);


--
-- Name: mcp_oauth_states id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states ALTER COLUMN id SET DEFAULT nextval('public.mcp_oauth_states_id_seq'::regclass);


--
-- Name: mcp_server_definitions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_definitions ALTER COLUMN id SET DEFAULT nextval('public.mcp_server_definitions_id_seq'::regclass);


--
-- Name: mcp_server_instances id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances ALTER COLUMN id SET DEFAULT nextval('public.mcp_server_instances_id_seq'::regclass);


--
-- Name: mcp_server_registry id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_registry ALTER COLUMN id SET DEFAULT nextval('public.mcp_server_registry_id_seq'::regclass);


--
-- Name: mcp_tool_call_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs ALTER COLUMN id SET DEFAULT nextval('public.mcp_tool_call_logs_id_seq'::regclass);


--
-- Name: memory id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory ALTER COLUMN id SET DEFAULT nextval('public.memory_id_seq'::regclass);


--
-- Name: memory_extraction_tracking id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking ALTER COLUMN id SET DEFAULT nextval('public.memory_extraction_tracking_id_seq'::regclass);


--
-- Name: memory_links id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_links ALTER COLUMN id SET DEFAULT nextval('public.memory_links_id_seq'::regclass);


--
-- Name: messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages ALTER COLUMN id SET DEFAULT nextval('public.messages_id_seq'::regclass);


--
-- Name: model_pricing_data id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_pricing_data ALTER COLUMN id SET DEFAULT nextval('public.model_pricing_data_id_seq'::regclass);


--
-- Name: notification_deliveries id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_deliveries ALTER COLUMN id SET DEFAULT nextval('public.notification_deliveries_id_seq'::regclass);


--
-- Name: notification_preferences id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_preferences ALTER COLUMN id SET DEFAULT nextval('public.notification_preferences_id_seq'::regclass);


--
-- Name: notification_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_templates ALTER COLUMN id SET DEFAULT nextval('public.notification_templates_id_seq'::regclass);


--
-- Name: notifications id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications ALTER COLUMN id SET DEFAULT nextval('public.notifications_id_seq'::regclass);


--
-- Name: oauth2_access_tokens id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_access_tokens ALTER COLUMN id SET DEFAULT nextval('public.oauth2_access_tokens_id_seq'::regclass);


--
-- Name: oauth2_authorization_codes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorization_codes ALTER COLUMN id SET DEFAULT nextval('public.oauth2_authorization_codes_id_seq'::regclass);


--
-- Name: oauth2_authorizations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorizations ALTER COLUMN id SET DEFAULT nextval('public.oauth2_authorizations_id_seq'::regclass);


--
-- Name: oauth2_clients id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_clients ALTER COLUMN id SET DEFAULT nextval('public.oauth2_clients_id_seq'::regclass);


--
-- Name: oauth2_refresh_tokens id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_refresh_tokens ALTER COLUMN id SET DEFAULT nextval('public.oauth2_refresh_tokens_id_seq'::regclass);


--
-- Name: oauth_provider_configs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth_provider_configs ALTER COLUMN id SET DEFAULT nextval('public.oauth_provider_configs_id_seq'::regclass);


--
-- Name: ontology_entities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_entities ALTER COLUMN id SET DEFAULT nextval('public.ontology_entities_id_seq'::regclass);


--
-- Name: ontology_extraction_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_extraction_logs ALTER COLUMN id SET DEFAULT nextval('public.ontology_extraction_logs_id_seq'::regclass);


--
-- Name: ontology_relationships id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships ALTER COLUMN id SET DEFAULT nextval('public.ontology_relationships_id_seq'::regclass);


--
-- Name: ontology_versions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_versions ALTER COLUMN id SET DEFAULT nextval('public.ontology_versions_id_seq'::regclass);


--
-- Name: peer_agent_cache id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.peer_agent_cache ALTER COLUMN id SET DEFAULT nextval('public.peer_agent_cache_id_seq'::regclass);


--
-- Name: pending_invites id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pending_invites ALTER COLUMN id SET DEFAULT nextval('public.pending_invites_id_seq'::regclass);


--
-- Name: periodic_task_health id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.periodic_task_health ALTER COLUMN id SET DEFAULT nextval('public.periodic_task_health_id_seq'::regclass);


--
-- Name: phone_messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages ALTER COLUMN id SET DEFAULT nextval('public.phone_messages_id_seq'::regclass);


--
-- Name: phone_number_bindings id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings ALTER COLUMN id SET DEFAULT nextval('public.phone_number_bindings_id_seq'::regclass);


--
-- Name: phone_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_providers ALTER COLUMN id SET DEFAULT nextval('public.phone_providers_id_seq'::regclass);


--
-- Name: phone_sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions ALTER COLUMN id SET DEFAULT nextval('public.phone_sessions_id_seq'::regclass);


--
-- Name: platform_analytics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_analytics ALTER COLUMN id SET DEFAULT nextval('public.platform_analytics_id_seq'::regclass);


--
-- Name: project_providers id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers ALTER COLUMN id SET DEFAULT nextval('public.project_providers_id_seq'::regclass);


--
-- Name: prompt_graph_executions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions ALTER COLUMN id SET DEFAULT nextval('public.prompt_graph_executions_id_seq'::regclass);


--
-- Name: prompt_graphs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graphs ALTER COLUMN id SET DEFAULT nextval('public.prompt_graphs_id_seq'::regclass);


--
-- Name: provider_model_capability_history id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_capability_history ALTER COLUMN id SET DEFAULT nextval('public.provider_model_capability_history_id_seq'::regclass);


--
-- Name: provider_model_snapshots id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_snapshots ALTER COLUMN id SET DEFAULT nextval('public.provider_model_snapshots_id_seq'::regclass);


--
-- Name: provider_models id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_models ALTER COLUMN id SET DEFAULT nextval('public.provider_models_id_seq'::regclass);


--
-- Name: public_interaction_limits id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interaction_limits ALTER COLUMN id SET DEFAULT nextval('public.public_interaction_limits_id_seq'::regclass);


--
-- Name: public_interactions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interactions ALTER COLUMN id SET DEFAULT nextval('public.public_interactions_id_seq'::regclass);


--
-- Name: resource_trigger_rules id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.resource_trigger_rules ALTER COLUMN id SET DEFAULT nextval('public.resource_trigger_rules_id_seq'::regclass);


--
-- Name: review_activities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_activities ALTER COLUMN id SET DEFAULT nextval('public.review_activities_id_seq'::regclass);


--
-- Name: review_assignments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments ALTER COLUMN id SET DEFAULT nextval('public.review_assignments_id_seq'::regclass);


--
-- Name: rlhf_signals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.rlhf_signals ALTER COLUMN id SET DEFAULT nextval('public.rlhf_signals_id_seq'::regclass);


--
-- Name: search_costs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs ALTER COLUMN id SET DEFAULT nextval('public.search_costs_id_seq'::regclass);


--
-- Name: seo_metadata id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata ALTER COLUMN id SET DEFAULT nextval('public.seo_metadata_id_seq'::regclass);


--
-- Name: sitewide_notices id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sitewide_notices ALTER COLUMN id SET DEFAULT nextval('public.sitewide_notices_id_seq'::regclass);


--
-- Name: social_activities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_activities ALTER COLUMN id SET DEFAULT nextval('public.social_activities_id_seq'::regclass);


--
-- Name: social_posts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts ALTER COLUMN id SET DEFAULT nextval('public.social_posts_id_seq'::regclass);


--
-- Name: social_reactions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions ALTER COLUMN id SET DEFAULT nextval('public.social_reactions_id_seq'::regclass);


--
-- Name: social_rooms id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_rooms ALTER COLUMN id SET DEFAULT nextval('public.social_rooms_id_seq'::regclass);


--
-- Name: summaries id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries ALTER COLUMN id SET DEFAULT nextval('public.summaries_id_seq'::regclass);


--
-- Name: system_integrity_reports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_integrity_reports ALTER COLUMN id SET DEFAULT nextval('public.system_integrity_reports_id_seq'::regclass);


--
-- Name: system_prompt_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_prompt_templates ALTER COLUMN id SET DEFAULT nextval('public.system_prompt_templates_id_seq'::regclass);


--
-- Name: task_approvals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals ALTER COLUMN id SET DEFAULT nextval('public.task_approvals_id_seq'::regclass);


--
-- Name: tasks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks ALTER COLUMN id SET DEFAULT nextval('public.tasks_id_seq'::regclass);


--
-- Name: test_executions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_executions ALTER COLUMN id SET DEFAULT nextval('public.test_executions_id_seq'::regclass);


--
-- Name: test_prompts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts ALTER COLUMN id SET DEFAULT nextval('public.test_prompts_id_seq'::regclass);


--
-- Name: test_suites id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites ALTER COLUMN id SET DEFAULT nextval('public.test_suites_id_seq'::regclass);


--
-- Name: test_variables id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_variables ALTER COLUMN id SET DEFAULT nextval('public.test_variables_id_seq'::regclass);


--
-- Name: tool_profiles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_profiles ALTER COLUMN id SET DEFAULT nextval('public.tool_profiles_id_seq'::regclass);


--
-- Name: user_ecosystem_memberships id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_ecosystem_memberships ALTER COLUMN id SET DEFAULT nextval('public.user_ecosystem_memberships_id_seq'::regclass);


--
-- Name: user_notice_dismissals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notice_dismissals ALTER COLUMN id SET DEFAULT nextval('public.user_notice_dismissals_id_seq'::regclass);


--
-- Name: user_sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions ALTER COLUMN id SET DEFAULT nextval('public.user_sessions_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: vector_audit_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_audit_logs ALTER COLUMN id SET DEFAULT nextval('public.vector_audit_logs_id_seq'::regclass);


--
-- Name: vector_db_analytics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_db_analytics ALTER COLUMN id SET DEFAULT nextval('public.vector_db_analytics_id_seq'::regclass);


--
-- Name: video_generation_costs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs ALTER COLUMN id SET DEFAULT nextval('public.video_generation_costs_id_seq'::regclass);


--
-- Name: visualizer_presets id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.visualizer_presets ALTER COLUMN id SET DEFAULT nextval('public.visualizer_presets_id_seq'::regclass);


--
-- Name: workflow_executions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions ALTER COLUMN id SET DEFAULT nextval('public.workflow_executions_id_seq'::regclass);


--
-- Name: workflow_node_executions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_node_executions ALTER COLUMN id SET DEFAULT nextval('public.workflow_node_executions_id_seq'::regclass);


--
-- Name: workflow_versions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_versions ALTER COLUMN id SET DEFAULT nextval('public.workflow_versions_id_seq'::regclass);


--
-- Name: a2a_tasks a2a_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks
    ADD CONSTRAINT a2a_tasks_pkey PRIMARY KEY (id);


--
-- Name: a2a_tasks a2a_tasks_task_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks
    ADD CONSTRAINT a2a_tasks_task_id_key UNIQUE (task_id);


--
-- Name: action_cost_assessments action_cost_assessments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments
    ADD CONSTRAINT action_cost_assessments_pkey PRIMARY KEY (id);


--
-- Name: adp_cache adp_cache_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adp_cache
    ADD CONSTRAINT adp_cache_pkey PRIMARY KEY (id);


--
-- Name: agent_analytics agent_analytics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_analytics
    ADD CONSTRAINT agent_analytics_pkey PRIMARY KEY (id);


--
-- Name: agent_avatars agent_avatars_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT agent_avatars_pkey PRIMARY KEY (id);


--
-- Name: agent_communication_bindings agent_communication_bindings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings
    ADD CONSTRAINT agent_communication_bindings_pkey PRIMARY KEY (id);


--
-- Name: agent_events agent_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_events
    ADD CONSTRAINT agent_events_pkey PRIMARY KEY (id);


--
-- Name: agent_forks agent_forks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks
    ADD CONSTRAINT agent_forks_pkey PRIMARY KEY (id);


--
-- Name: agent_interests agent_interests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_interests
    ADD CONSTRAINT agent_interests_pkey PRIMARY KEY (id);


--
-- Name: agent_job_assignments agent_job_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_job_assignments
    ADD CONSTRAINT agent_job_assignments_pkey PRIMARY KEY (id);


--
-- Name: agent_mcp_permissions agent_mcp_permissions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions
    ADD CONSTRAINT agent_mcp_permissions_pkey PRIMARY KEY (id);


--
-- Name: agent_memories agent_memories_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_memories
    ADD CONSTRAINT agent_memories_pkey PRIMARY KEY (id);


--
-- Name: agent_presence agent_presence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_presence
    ADD CONSTRAINT agent_presence_pkey PRIMARY KEY (agent_id);


--
-- Name: agent_quotas agent_quotas_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_quotas
    ADD CONSTRAINT agent_quotas_pkey PRIMARY KEY (id);


--
-- Name: agent_relationships agent_relationships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships
    ADD CONSTRAINT agent_relationships_pkey PRIMARY KEY (id);


--
-- Name: agent_response_reviews agent_response_reviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_pkey PRIMARY KEY (id);


--
-- Name: agent_reviews agent_reviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_reviews
    ADD CONSTRAINT agent_reviews_pkey PRIMARY KEY (id);


--
-- Name: agent_social_cursors agent_social_cursors_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_social_cursors
    ADD CONSTRAINT agent_social_cursors_pkey PRIMARY KEY (id);


--
-- Name: agent_tool_configs agent_tool_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tool_configs
    ADD CONSTRAINT agent_tool_configs_pkey PRIMARY KEY (id);


--
-- Name: agent_travel_logs agent_travel_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_travel_logs
    ADD CONSTRAINT agent_travel_logs_pkey PRIMARY KEY (id);


--
-- Name: agents agents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_pkey PRIMARY KEY (id);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: artifact_manifests artifact_manifests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.artifact_manifests
    ADD CONSTRAINT artifact_manifests_pkey PRIMARY KEY (id);


--
-- Name: avatar_generation_costs avatar_generation_costs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.avatar_generation_costs
    ADD CONSTRAINT avatar_generation_costs_pkey PRIMARY KEY (id);


--
-- Name: batch_executions batch_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batch_executions
    ADD CONSTRAINT batch_executions_pkey PRIMARY KEY (id);


--
-- Name: calendar_providers calendar_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_pkey PRIMARY KEY (id);


--
-- Name: checkpoint_blobs checkpoint_blobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkpoint_blobs
    ADD CONSTRAINT checkpoint_blobs_pkey PRIMARY KEY (thread_id, checkpoint_ns, channel, version);


--
-- Name: checkpoint_migrations checkpoint_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkpoint_migrations
    ADD CONSTRAINT checkpoint_migrations_pkey PRIMARY KEY (v);


--
-- Name: checkpoint_writes checkpoint_writes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkpoint_writes
    ADD CONSTRAINT checkpoint_writes_pkey PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx);


--
-- Name: checkpoints checkpoints_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkpoints
    ADD CONSTRAINT checkpoints_pkey PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id);


--
-- Name: communication_providers communication_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_providers
    ADD CONSTRAINT communication_providers_pkey PRIMARY KEY (id);


--
-- Name: connected_accounts connected_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.connected_accounts
    ADD CONSTRAINT connected_accounts_pkey PRIMARY KEY (id);


--
-- Name: content_categories content_categories_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_categories
    ADD CONSTRAINT content_categories_pkey PRIMARY KEY (id);


--
-- Name: content content_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_pkey PRIMARY KEY (id);


--
-- Name: conversation_analytics conversation_analytics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_analytics
    ADD CONSTRAINT conversation_analytics_pkey PRIMARY KEY (id);


--
-- Name: conversation_participants conversation_participants_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_participants
    ADD CONSTRAINT conversation_participants_pkey PRIMARY KEY (id);


--
-- Name: conversations conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_pkey PRIMARY KEY (id);


--
-- Name: conversations conversations_share_link_token_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_share_link_token_key UNIQUE (share_link_token);


--
-- Name: dashboard_snapshots dashboard_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dashboard_snapshots
    ADD CONSTRAINT dashboard_snapshots_pkey PRIMARY KEY (id);


--
-- Name: data_residency_policies data_residency_policies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_residency_policies
    ADD CONSTRAINT data_residency_policies_pkey PRIMARY KEY (id);


--
-- Name: data_residency_policies data_residency_policies_policy_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_residency_policies
    ADD CONSTRAINT data_residency_policies_policy_name_key UNIQUE (policy_name);


--
-- Name: database_providers database_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.database_providers
    ADD CONSTRAINT database_providers_pkey PRIMARY KEY (id);


--
-- Name: database_providers database_providers_provider_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.database_providers
    ADD CONSTRAINT database_providers_provider_name_key UNIQUE (provider_name);


--
-- Name: degradation_events degradation_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.degradation_events
    ADD CONSTRAINT degradation_events_pkey PRIMARY KEY (id);


--
-- Name: degradation_states degradation_states_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.degradation_states
    ADD CONSTRAINT degradation_states_pkey PRIMARY KEY (id);


--
-- Name: detailed_log_context detailed_log_context_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.detailed_log_context
    ADD CONSTRAINT detailed_log_context_pkey PRIMARY KEY (id);


--
-- Name: diagnostic_exports diagnostic_exports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.diagnostic_exports
    ADD CONSTRAINT diagnostic_exports_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_analytics ecosystem_analytics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_analytics
    ADD CONSTRAINT ecosystem_analytics_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_api_keys ecosystem_api_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_api_keys
    ADD CONSTRAINT ecosystem_api_keys_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_avatar_library ecosystem_avatar_library_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_avatar_library
    ADD CONSTRAINT ecosystem_avatar_library_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_data_residency_configs ecosystem_data_residency_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_data_residency_configs
    ADD CONSTRAINT ecosystem_data_residency_configs_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_database_configs ecosystem_database_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_database_configs
    ADD CONSTRAINT ecosystem_database_configs_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_discoverability ecosystem_discoverability_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_discoverability
    ADD CONSTRAINT ecosystem_discoverability_pkey PRIMARY KEY (ecosystem_id);


--
-- Name: ecosystem_document_chunks ecosystem_document_chunks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_document_chunks
    ADD CONSTRAINT ecosystem_document_chunks_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_documents ecosystem_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_documents
    ADD CONSTRAINT ecosystem_documents_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_followers ecosystem_followers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_followers
    ADD CONSTRAINT ecosystem_followers_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_forks ecosystem_forks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks
    ADD CONSTRAINT ecosystem_forks_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_onboarding_drafts ecosystem_onboarding_drafts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_onboarding_drafts
    ADD CONSTRAINT ecosystem_onboarding_drafts_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_quotas ecosystem_quotas_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_quotas
    ADD CONSTRAINT ecosystem_quotas_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_reviews ecosystem_reviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_reviews
    ADD CONSTRAINT ecosystem_reviews_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_secrets_config ecosystem_secrets_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets_config
    ADD CONSTRAINT ecosystem_secrets_config_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_secrets ecosystem_secrets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets
    ADD CONSTRAINT ecosystem_secrets_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_task_approval_rules ecosystem_task_approval_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_task_approval_rules
    ADD CONSTRAINT ecosystem_task_approval_rules_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_vector_collections ecosystem_vector_collections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections
    ADD CONSTRAINT ecosystem_vector_collections_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_vector_providers ecosystem_vector_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_providers
    ADD CONSTRAINT ecosystem_vector_providers_pkey PRIMARY KEY (id);


--
-- Name: ecosystem_visitor_sessions ecosystem_visitor_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_visitor_sessions
    ADD CONSTRAINT ecosystem_visitor_sessions_pkey PRIMARY KEY (id);


--
-- Name: ecosystems ecosystems_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystems
    ADD CONSTRAINT ecosystems_name_key UNIQUE (name);


--
-- Name: ecosystems ecosystems_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystems
    ADD CONSTRAINT ecosystems_pkey PRIMARY KEY (id);


--
-- Name: email_providers email_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_providers
    ADD CONSTRAINT email_providers_pkey PRIMARY KEY (id);


--
-- Name: federated_content_access federated_content_access_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access
    ADD CONSTRAINT federated_content_access_pkey PRIMARY KEY (id);


--
-- Name: federated_invocation_traces federated_invocation_traces_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_invocation_traces
    ADD CONSTRAINT federated_invocation_traces_pkey PRIMARY KEY (id);


--
-- Name: federated_peers federated_peers_instance_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_peers
    ADD CONSTRAINT federated_peers_instance_id_key UNIQUE (instance_id);


--
-- Name: federated_peers federated_peers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_peers
    ADD CONSTRAINT federated_peers_pkey PRIMARY KEY (id);


--
-- Name: federation_abuse_reports federation_abuse_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT federation_abuse_reports_pkey PRIMARY KEY (id);


--
-- Name: federation_config federation_config_is_active_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_config
    ADD CONSTRAINT federation_config_is_active_key UNIQUE (is_active);


--
-- Name: federation_config federation_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_config
    ADD CONSTRAINT federation_config_pkey PRIMARY KEY (id);


--
-- Name: file_processing_jobs file_processing_jobs_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_processing_jobs
    ADD CONSTRAINT file_processing_jobs_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: file_processing_jobs file_processing_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_processing_jobs
    ADD CONSTRAINT file_processing_jobs_pkey PRIMARY KEY (id);


--
-- Name: file_storage_providers file_storage_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_storage_providers
    ADD CONSTRAINT file_storage_providers_pkey PRIMARY KEY (id);


--
-- Name: file_versions file_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_versions
    ADD CONSTRAINT file_versions_pkey PRIMARY KEY (id);


--
-- Name: files files_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files
    ADD CONSTRAINT files_pkey PRIMARY KEY (id);


--
-- Name: focus_statuses focus_statuses_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.focus_statuses
    ADD CONSTRAINT focus_statuses_pkey PRIMARY KEY (id);


--
-- Name: glossary_terms glossary_terms_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_pkey PRIMARY KEY (id);


--
-- Name: job_installs job_installs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_installs
    ADD CONSTRAINT job_installs_pkey PRIMARY KEY (id);


--
-- Name: job_releases job_releases_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_releases
    ADD CONSTRAINT job_releases_pkey PRIMARY KEY (id);


--
-- Name: job_results job_results_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_results
    ADD CONSTRAINT job_results_pkey PRIMARY KEY (id);


--
-- Name: job_templates job_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_templates
    ADD CONSTRAINT job_templates_pkey PRIMARY KEY (id);


--
-- Name: langgraph_workflows langgraph_workflows_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.langgraph_workflows
    ADD CONSTRAINT langgraph_workflows_pkey PRIMARY KEY (id);


--
-- Name: llm_cost_records llm_cost_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records
    ADD CONSTRAINT llm_cost_records_pkey PRIMARY KEY (id);


--
-- Name: log_aggregations log_aggregations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_aggregations
    ADD CONSTRAINT log_aggregations_pkey PRIMARY KEY (id);


--
-- Name: log_entries log_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries
    ADD CONSTRAINT log_entries_pkey PRIMARY KEY (id);


--
-- Name: mcp_discovered_prompts mcp_discovered_prompts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_prompts
    ADD CONSTRAINT mcp_discovered_prompts_pkey PRIMARY KEY (id);


--
-- Name: mcp_discovered_resources mcp_discovered_resources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_resources
    ADD CONSTRAINT mcp_discovered_resources_pkey PRIMARY KEY (id);


--
-- Name: mcp_discovered_tools mcp_discovered_tools_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_tools
    ADD CONSTRAINT mcp_discovered_tools_pkey PRIMARY KEY (id);


--
-- Name: mcp_oauth_providers mcp_oauth_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_providers
    ADD CONSTRAINT mcp_oauth_providers_pkey PRIMARY KEY (id);


--
-- Name: mcp_oauth_states mcp_oauth_states_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_pkey PRIMARY KEY (id);


--
-- Name: mcp_server_definitions mcp_server_definitions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_definitions
    ADD CONSTRAINT mcp_server_definitions_pkey PRIMARY KEY (id);


--
-- Name: mcp_server_instances mcp_server_instances_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances
    ADD CONSTRAINT mcp_server_instances_pkey PRIMARY KEY (id);


--
-- Name: mcp_server_registry mcp_server_registry_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_registry
    ADD CONSTRAINT mcp_server_registry_pkey PRIMARY KEY (id);


--
-- Name: mcp_tool_call_logs mcp_tool_call_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs
    ADD CONSTRAINT mcp_tool_call_logs_pkey PRIMARY KEY (id);


--
-- Name: memory_extraction_tracking memory_extraction_tracking_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking
    ADD CONSTRAINT memory_extraction_tracking_pkey PRIMARY KEY (id);


--
-- Name: memory_links memory_links_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_links
    ADD CONSTRAINT memory_links_pkey PRIMARY KEY (id);


--
-- Name: memory memory_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory
    ADD CONSTRAINT memory_pkey PRIMARY KEY (id);


--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);


--
-- Name: model_pricing_data model_pricing_data_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_pricing_data
    ADD CONSTRAINT model_pricing_data_pkey PRIMARY KEY (id);


--
-- Name: notification_deliveries notification_deliveries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_deliveries
    ADD CONSTRAINT notification_deliveries_pkey PRIMARY KEY (id);


--
-- Name: notification_preferences notification_preferences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_pkey PRIMARY KEY (id);


--
-- Name: notification_templates notification_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_templates
    ADD CONSTRAINT notification_templates_pkey PRIMARY KEY (id);


--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);


--
-- Name: oauth2_access_tokens oauth2_access_tokens_access_token_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_access_tokens
    ADD CONSTRAINT oauth2_access_tokens_access_token_key UNIQUE (access_token);


--
-- Name: oauth2_access_tokens oauth2_access_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_access_tokens
    ADD CONSTRAINT oauth2_access_tokens_pkey PRIMARY KEY (id);


--
-- Name: oauth2_authorization_codes oauth2_authorization_codes_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorization_codes
    ADD CONSTRAINT oauth2_authorization_codes_code_key UNIQUE (code);


--
-- Name: oauth2_authorization_codes oauth2_authorization_codes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorization_codes
    ADD CONSTRAINT oauth2_authorization_codes_pkey PRIMARY KEY (id);


--
-- Name: oauth2_authorizations oauth2_authorizations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorizations
    ADD CONSTRAINT oauth2_authorizations_pkey PRIMARY KEY (id);


--
-- Name: oauth2_clients oauth2_clients_client_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_clients
    ADD CONSTRAINT oauth2_clients_client_id_key UNIQUE (client_id);


--
-- Name: oauth2_clients oauth2_clients_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_clients
    ADD CONSTRAINT oauth2_clients_pkey PRIMARY KEY (id);


--
-- Name: oauth2_refresh_tokens oauth2_refresh_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_refresh_tokens
    ADD CONSTRAINT oauth2_refresh_tokens_pkey PRIMARY KEY (id);


--
-- Name: oauth2_refresh_tokens oauth2_refresh_tokens_refresh_token_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_refresh_tokens
    ADD CONSTRAINT oauth2_refresh_tokens_refresh_token_key UNIQUE (refresh_token);


--
-- Name: oauth_provider_configs oauth_provider_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth_provider_configs
    ADD CONSTRAINT oauth_provider_configs_pkey PRIMARY KEY (id);


--
-- Name: ontology_entities ontology_entities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_entities
    ADD CONSTRAINT ontology_entities_pkey PRIMARY KEY (id);


--
-- Name: ontology_extraction_logs ontology_extraction_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_extraction_logs
    ADD CONSTRAINT ontology_extraction_logs_pkey PRIMARY KEY (id);


--
-- Name: ontology_relationships ontology_relationships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships
    ADD CONSTRAINT ontology_relationships_pkey PRIMARY KEY (id);


--
-- Name: ontology_versions ontology_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_versions
    ADD CONSTRAINT ontology_versions_pkey PRIMARY KEY (id);


--
-- Name: peer_agent_cache peer_agent_cache_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.peer_agent_cache
    ADD CONSTRAINT peer_agent_cache_pkey PRIMARY KEY (id);


--
-- Name: pending_invites pending_invites_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pending_invites
    ADD CONSTRAINT pending_invites_pkey PRIMARY KEY (id);


--
-- Name: periodic_task_health periodic_task_health_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.periodic_task_health
    ADD CONSTRAINT periodic_task_health_pkey PRIMARY KEY (id);


--
-- Name: phone_messages phone_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages
    ADD CONSTRAINT phone_messages_pkey PRIMARY KEY (id);


--
-- Name: phone_number_bindings phone_number_bindings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings
    ADD CONSTRAINT phone_number_bindings_pkey PRIMARY KEY (id);


--
-- Name: phone_providers phone_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_providers
    ADD CONSTRAINT phone_providers_pkey PRIMARY KEY (id);


--
-- Name: phone_sessions phone_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_pkey PRIMARY KEY (id);


--
-- Name: platform_analytics platform_analytics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_analytics
    ADD CONSTRAINT platform_analytics_pkey PRIMARY KEY (id);


--
-- Name: project_providers project_providers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_pkey PRIMARY KEY (id);


--
-- Name: prompt_graph_executions prompt_graph_executions_execution_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_execution_id_key UNIQUE (execution_id);


--
-- Name: prompt_graph_executions prompt_graph_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_pkey PRIMARY KEY (id);


--
-- Name: prompt_graphs prompt_graphs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graphs
    ADD CONSTRAINT prompt_graphs_pkey PRIMARY KEY (id);


--
-- Name: provider_model_capability_history provider_model_capability_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_capability_history
    ADD CONSTRAINT provider_model_capability_history_pkey PRIMARY KEY (id);


--
-- Name: provider_model_snapshots provider_model_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_snapshots
    ADD CONSTRAINT provider_model_snapshots_pkey PRIMARY KEY (id);


--
-- Name: provider_models provider_models_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_models
    ADD CONSTRAINT provider_models_pkey PRIMARY KEY (id);


--
-- Name: public_interaction_limits public_interaction_limits_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interaction_limits
    ADD CONSTRAINT public_interaction_limits_pkey PRIMARY KEY (id);


--
-- Name: public_interactions public_interactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interactions
    ADD CONSTRAINT public_interactions_pkey PRIMARY KEY (id);


--
-- Name: resource_trigger_rules resource_trigger_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.resource_trigger_rules
    ADD CONSTRAINT resource_trigger_rules_pkey PRIMARY KEY (id);


--
-- Name: review_activities review_activities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_activities
    ADD CONSTRAINT review_activities_pkey PRIMARY KEY (id);


--
-- Name: review_assignments review_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments
    ADD CONSTRAINT review_assignments_pkey PRIMARY KEY (id);


--
-- Name: rlhf_signals rlhf_signals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.rlhf_signals
    ADD CONSTRAINT rlhf_signals_pkey PRIMARY KEY (id);


--
-- Name: search_costs search_costs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs
    ADD CONSTRAINT search_costs_pkey PRIMARY KEY (id);


--
-- Name: seo_metadata seo_metadata_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata
    ADD CONSTRAINT seo_metadata_pkey PRIMARY KEY (id);


--
-- Name: sitewide_notices sitewide_notices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sitewide_notices
    ADD CONSTRAINT sitewide_notices_pkey PRIMARY KEY (id);


--
-- Name: social_activities social_activities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_activities
    ADD CONSTRAINT social_activities_pkey PRIMARY KEY (id);


--
-- Name: social_posts social_posts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_pkey PRIMARY KEY (id);


--
-- Name: social_reactions social_reactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions
    ADD CONSTRAINT social_reactions_pkey PRIMARY KEY (id);


--
-- Name: social_rooms social_rooms_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_rooms
    ADD CONSTRAINT social_rooms_pkey PRIMARY KEY (id);


--
-- Name: summaries summaries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries
    ADD CONSTRAINT summaries_pkey PRIMARY KEY (id);


--
-- Name: system_integrity_reports system_integrity_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_integrity_reports
    ADD CONSTRAINT system_integrity_reports_pkey PRIMARY KEY (id);


--
-- Name: system_prompt_templates system_prompt_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_prompt_templates
    ADD CONSTRAINT system_prompt_templates_pkey PRIMARY KEY (id);


--
-- Name: task_approvals task_approvals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals
    ADD CONSTRAINT task_approvals_pkey PRIMARY KEY (id);


--
-- Name: tasks tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_pkey PRIMARY KEY (id);


--
-- Name: test_executions test_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_executions
    ADD CONSTRAINT test_executions_pkey PRIMARY KEY (id);


--
-- Name: test_prompts test_prompts_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_name_key UNIQUE (name);


--
-- Name: test_prompts test_prompts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_pkey PRIMARY KEY (id);


--
-- Name: test_suites test_suites_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites
    ADD CONSTRAINT test_suites_name_key UNIQUE (name);


--
-- Name: test_suites test_suites_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites
    ADD CONSTRAINT test_suites_pkey PRIMARY KEY (id);


--
-- Name: test_variables test_variables_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_variables
    ADD CONSTRAINT test_variables_pkey PRIMARY KEY (id);


--
-- Name: tool_profiles tool_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_profiles
    ADD CONSTRAINT tool_profiles_pkey PRIMARY KEY (id);


--
-- Name: provider_model_snapshots uix_ecosystem_provider_model_snapshot; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_snapshots
    ADD CONSTRAINT uix_ecosystem_provider_model_snapshot UNIQUE (ecosystem_id, provider, model_id);


--
-- Name: provider_models uix_provider_model; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_models
    ADD CONSTRAINT uix_provider_model UNIQUE (provider, model_name);


--
-- Name: agent_avatars uq_active_avatar_per_agent; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT uq_active_avatar_per_agent UNIQUE (agent_id, is_active);


--
-- Name: agent_communication_bindings uq_agent_communication_binding; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings
    ADD CONSTRAINT uq_agent_communication_binding UNIQUE (agent_id, communication_provider_id, channel_id);


--
-- Name: agent_forks uq_agent_fork; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks
    ADD CONSTRAINT uq_agent_fork UNIQUE (original_agent_id, forked_agent_id);


--
-- Name: agent_job_assignments uq_agent_job_install; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_job_assignments
    ADD CONSTRAINT uq_agent_job_install UNIQUE (agent_id, job_install_id);


--
-- Name: agent_mcp_permissions uq_agent_mcp_instance; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions
    ADD CONSTRAINT uq_agent_mcp_instance UNIQUE (agent_id, mcp_instance_id);


--
-- Name: agent_reviews uq_agent_review; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_reviews
    ADD CONSTRAINT uq_agent_review UNIQUE (agent_id, user_id);


--
-- Name: agent_social_cursors uq_agent_social_cursors_ecosystem_agent; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_social_cursors
    ADD CONSTRAINT uq_agent_social_cursors_ecosystem_agent UNIQUE (ecosystem_id, agent_id);


--
-- Name: agent_tool_configs uq_agent_tool_config; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tool_configs
    ADD CONSTRAINT uq_agent_tool_config UNIQUE (agent_id, tool_name);


--
-- Name: calendar_providers uq_calendar_provider_ecosystem_agent; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT uq_calendar_provider_ecosystem_agent UNIQUE (ecosystem_id, provider_name, agent_id);


--
-- Name: connected_accounts uq_connected_account_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.connected_accounts
    ADD CONSTRAINT uq_connected_account_email UNIQUE (ecosystem_id, provider_type, account_email);


--
-- Name: degradation_states uq_degradation_scope_entity; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.degradation_states
    ADD CONSTRAINT uq_degradation_scope_entity UNIQUE (scope, entity_id);


--
-- Name: content_categories uq_ecosystem_category_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_categories
    ADD CONSTRAINT uq_ecosystem_category_slug UNIQUE (ecosystem_id, slug);


--
-- Name: content uq_ecosystem_content_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT uq_ecosystem_content_slug UNIQUE (ecosystem_id, slug);


--
-- Name: ecosystem_followers uq_ecosystem_follower; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_followers
    ADD CONSTRAINT uq_ecosystem_follower UNIQUE (ecosystem_id, user_id);


--
-- Name: ecosystem_forks uq_ecosystem_fork; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks
    ADD CONSTRAINT uq_ecosystem_fork UNIQUE (original_ecosystem_id, forked_ecosystem_id);


--
-- Name: ecosystem_reviews uq_ecosystem_review; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_reviews
    ADD CONSTRAINT uq_ecosystem_review UNIQUE (ecosystem_id, user_id);


--
-- Name: ecosystem_secrets uq_ecosystem_secret_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets
    ADD CONSTRAINT uq_ecosystem_secret_key UNIQUE (ecosystem_id, secret_key);


--
-- Name: ecosystem_secrets_config uq_ecosystem_secrets_config; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets_config
    ADD CONSTRAINT uq_ecosystem_secrets_config UNIQUE (ecosystem_id);


--
-- Name: focus_statuses uq_focus_status_entity; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.focus_statuses
    ADD CONSTRAINT uq_focus_status_entity UNIQUE (entity_type, entity_id);


--
-- Name: public_interaction_limits uq_interaction_limit; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interaction_limits
    ADD CONSTRAINT uq_interaction_limit UNIQUE (identifier, resource_type, resource_id, window_start);


--
-- Name: job_installs uq_job_install_ecosystem_release; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_installs
    ADD CONSTRAINT uq_job_install_ecosystem_release UNIQUE (ecosystem_id, release_id);


--
-- Name: job_releases uq_job_release_template_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_releases
    ADD CONSTRAINT uq_job_release_template_version UNIQUE (template_id, version);


--
-- Name: job_templates uq_job_template_owner_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_templates
    ADD CONSTRAINT uq_job_template_owner_slug UNIQUE (owner_ecosystem_id, slug);


--
-- Name: llm_cost_records uq_llm_cost_records_message_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records
    ADD CONSTRAINT uq_llm_cost_records_message_id UNIQUE (message_id);


--
-- Name: log_aggregations uq_log_aggregations_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_aggregations
    ADD CONSTRAINT uq_log_aggregations_key UNIQUE (ecosystem_id, aggregation_date, aggregation_hour);


--
-- Name: mcp_server_instances uq_mcp_instance_per_ecosystem_region; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances
    ADD CONSTRAINT uq_mcp_instance_per_ecosystem_region UNIQUE (definition_id, ecosystem_id, region);


--
-- Name: notification_preferences uq_notification_preference; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT uq_notification_preference UNIQUE (user_id, ecosystem_id, category);


--
-- Name: notification_templates uq_notification_template_type; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_templates
    ADD CONSTRAINT uq_notification_template_type UNIQUE (type);


--
-- Name: oauth_provider_configs uq_oauth_provider_ecosystem; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth_provider_configs
    ADD CONSTRAINT uq_oauth_provider_ecosystem UNIQUE (ecosystem_id, provider_name);


--
-- Name: periodic_task_health uq_periodic_task_health_task_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.periodic_task_health
    ADD CONSTRAINT uq_periodic_task_health_task_name UNIQUE (task_name);


--
-- Name: phone_messages uq_phone_messages_provider_message_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages
    ADD CONSTRAINT uq_phone_messages_provider_message_id UNIQUE (provider_message_id);


--
-- Name: phone_number_bindings uq_phone_number_bindings_phone_number_e164; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings
    ADD CONSTRAINT uq_phone_number_bindings_phone_number_e164 UNIQUE (phone_number_e164);


--
-- Name: phone_sessions uq_phone_sessions_provider_call_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT uq_phone_sessions_provider_call_id UNIQUE (provider_call_id);


--
-- Name: project_providers uq_project_provider_ecosystem_agent; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT uq_project_provider_ecosystem_agent UNIQUE (ecosystem_id, provider_name, agent_id);


--
-- Name: seo_metadata uq_seo_metadata_subject; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata
    ADD CONSTRAINT uq_seo_metadata_subject UNIQUE (subject_type, subject_id);


--
-- Name: mcp_discovered_prompts uq_server_prompt; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_prompts
    ADD CONSTRAINT uq_server_prompt UNIQUE (server_instance_id, prompt_name);


--
-- Name: mcp_discovered_resources uq_server_resource; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_resources
    ADD CONSTRAINT uq_server_resource UNIQUE (server_instance_id, uri);


--
-- Name: mcp_discovered_tools uq_server_tool; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_tools
    ADD CONSTRAINT uq_server_tool UNIQUE (server_instance_id, tool_name);


--
-- Name: social_rooms uq_social_rooms_owner_scope_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_rooms
    ADD CONSTRAINT uq_social_rooms_owner_scope_slug UNIQUE (owner_ecosystem_id, scope, slug);


--
-- Name: summaries uq_summary_subject; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries
    ADD CONSTRAINT uq_summary_subject UNIQUE (subject_type, subject_id);


--
-- Name: system_prompt_templates uq_template_key_ecosystem; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_prompt_templates
    ADD CONSTRAINT uq_template_key_ecosystem UNIQUE (template_key, ecosystem_id);


--
-- Name: tool_profiles uq_tool_profile_eco; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_profiles
    ADD CONSTRAINT uq_tool_profile_eco UNIQUE (tool_name, ecosystem_id);


--
-- Name: user_ecosystem_memberships uq_user_ecosystem; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_ecosystem_memberships
    ADD CONSTRAINT uq_user_ecosystem UNIQUE (user_id, ecosystem_id);


--
-- Name: user_notice_dismissals uq_user_notice_dismissal; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notice_dismissals
    ADD CONSTRAINT uq_user_notice_dismissal UNIQUE (user_id, notice_id);


--
-- Name: users uq_user_oauth_provider; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT uq_user_oauth_provider UNIQUE (oauth_provider, oauth_provider_id);


--
-- Name: visualizer_presets uq_viz_preset_ecosystem_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.visualizer_presets
    ADD CONSTRAINT uq_viz_preset_ecosystem_slug UNIQUE (ecosystem_id, slug);


--
-- Name: langgraph_workflows uq_workflow_ecosystem_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.langgraph_workflows
    ADD CONSTRAINT uq_workflow_ecosystem_slug UNIQUE (ecosystem_id, slug);


--
-- Name: user_ecosystem_memberships user_ecosystem_memberships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_ecosystem_memberships
    ADD CONSTRAINT user_ecosystem_memberships_pkey PRIMARY KEY (id);


--
-- Name: user_notice_dismissals user_notice_dismissals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notice_dismissals
    ADD CONSTRAINT user_notice_dismissals_pkey PRIMARY KEY (id);


--
-- Name: user_sessions user_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_pkey PRIMARY KEY (id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: vector_audit_logs vector_audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_audit_logs
    ADD CONSTRAINT vector_audit_logs_pkey PRIMARY KEY (id);


--
-- Name: vector_db_analytics vector_db_analytics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_db_analytics
    ADD CONSTRAINT vector_db_analytics_pkey PRIMARY KEY (id);


--
-- Name: video_generation_costs video_generation_costs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs
    ADD CONSTRAINT video_generation_costs_pkey PRIMARY KEY (id);


--
-- Name: visualizer_presets visualizer_presets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.visualizer_presets
    ADD CONSTRAINT visualizer_presets_pkey PRIMARY KEY (id);


--
-- Name: workflow_executions workflow_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions
    ADD CONSTRAINT workflow_executions_pkey PRIMARY KEY (id);


--
-- Name: workflow_node_executions workflow_node_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_node_executions
    ADD CONSTRAINT workflow_node_executions_pkey PRIMARY KEY (id);


--
-- Name: workflow_versions workflow_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_versions
    ADD CONSTRAINT workflow_versions_pkey PRIMARY KEY (id);


--
-- Name: checkpoint_blobs_thread_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX checkpoint_blobs_thread_id_idx ON public.checkpoint_blobs USING btree (thread_id);


--
-- Name: checkpoint_writes_thread_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX checkpoint_writes_thread_id_idx ON public.checkpoint_writes USING btree (thread_id);


--
-- Name: checkpoints_thread_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX checkpoints_thread_id_idx ON public.checkpoints USING btree (thread_id);


--
-- Name: idx_agent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_agent ON public.notifications USING btree (agent_id, created_at);


--
-- Name: idx_agent_avatars_agent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_agent_avatars_agent ON public.agent_avatars USING btree (agent_id);


--
-- Name: idx_agent_avatars_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_agent_avatars_ecosystem ON public.agent_avatars USING btree (ecosystem_id);


--
-- Name: idx_agent_avatars_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_agent_avatars_status ON public.agent_avatars USING btree (processing_status);


--
-- Name: idx_avatar_cost_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_avatar_cost_date ON public.avatar_generation_costs USING btree (created_at);


--
-- Name: idx_avatar_cost_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_avatar_cost_ecosystem ON public.avatar_generation_costs USING btree (ecosystem_id);


--
-- Name: idx_avatar_library_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_avatar_library_ecosystem ON public.ecosystem_avatar_library USING btree (ecosystem_id);


--
-- Name: idx_avatar_library_public; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_avatar_library_public ON public.ecosystem_avatar_library USING btree (is_public);


--
-- Name: idx_calendar_providers_default; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_calendar_providers_default ON public.calendar_providers USING btree (ecosystem_id, is_default);


--
-- Name: idx_calendar_providers_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_calendar_providers_ecosystem ON public.calendar_providers USING btree (ecosystem_id, is_active);


--
-- Name: idx_connected_accounts_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_connected_accounts_ecosystem ON public.connected_accounts USING btree (ecosystem_id, is_active);


--
-- Name: idx_connected_accounts_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_connected_accounts_provider ON public.connected_accounts USING btree (provider_type, is_active);


--
-- Name: idx_content_ecosystem_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_ecosystem_slug ON public.content USING btree (ecosystem_id, slug);


--
-- Name: idx_conversations_eco_agent_status_last_activity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_conversations_eco_agent_status_last_activity ON public.conversations USING btree (ecosystem_id, agent_id, status, last_activity_at);


--
-- Name: idx_conversations_eco_status_last_activity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_conversations_eco_status_last_activity ON public.conversations USING btree (ecosystem_id, status, last_activity_at);


--
-- Name: idx_dashboard_snapshot_latest; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_dashboard_snapshot_latest ON public.dashboard_snapshots USING btree (scope, ecosystem_id, snapshot_at);


--
-- Name: idx_dashboard_snapshot_scope_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_dashboard_snapshot_scope_ecosystem ON public.dashboard_snapshots USING btree (scope, ecosystem_id);


--
-- Name: idx_degradation_event_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_degradation_event_created ON public.degradation_events USING btree (created_at);


--
-- Name: idx_degradation_event_scope_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_degradation_event_scope_entity ON public.degradation_events USING btree (scope, entity_id);


--
-- Name: idx_degradation_scope_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_degradation_scope_entity ON public.degradation_states USING btree (scope, entity_id);


--
-- Name: idx_degradation_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_degradation_status ON public.degradation_states USING btree (status);


--
-- Name: idx_diagnostic_export_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_diagnostic_export_created ON public.diagnostic_exports USING btree (created_at);


--
-- Name: idx_diagnostic_export_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_diagnostic_export_ecosystem ON public.diagnostic_exports USING btree (ecosystem_id);


--
-- Name: idx_diagnostic_export_expires; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_diagnostic_export_expires ON public.diagnostic_exports USING btree (expires_at);


--
-- Name: idx_diagnostic_export_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_diagnostic_export_type ON public.diagnostic_exports USING btree (export_type);


--
-- Name: idx_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ecosystem ON public.notifications USING btree (ecosystem_id, created_at);


--
-- Name: idx_entity_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_entity_lookup ON public.focus_statuses USING btree (entity_type, entity_id);


--
-- Name: idx_integrity_scope_ecosystem_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_integrity_scope_ecosystem_created ON public.system_integrity_reports USING btree (scope, ecosystem_id, created_at);


--
-- Name: idx_integrity_status_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_integrity_status_created ON public.system_integrity_reports USING btree (status, created_at);


--
-- Name: idx_notification_channel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notification_channel ON public.notification_deliveries USING btree (notification_id, channel);


--
-- Name: idx_onboarding_draft_created_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_onboarding_draft_created_by ON public.ecosystem_onboarding_drafts USING btree (created_by_user_id);


--
-- Name: idx_onboarding_draft_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_onboarding_draft_status ON public.ecosystem_onboarding_drafts USING btree (status);


--
-- Name: idx_periodic_task_health_task_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_periodic_task_health_task_name ON public.periodic_task_health USING btree (task_name);


--
-- Name: idx_seo_metadata_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_seo_metadata_ecosystem ON public.seo_metadata USING btree (ecosystem_id);


--
-- Name: idx_seo_metadata_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_seo_metadata_subject ON public.seo_metadata USING btree (subject_type, subject_id);


--
-- Name: idx_seo_metadata_updated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_seo_metadata_updated ON public.seo_metadata USING btree (updated_at);


--
-- Name: idx_sitewide_notices_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sitewide_notices_active ON public.sitewide_notices USING btree (is_active, ecosystem_id);


--
-- Name: idx_sitewide_notices_priority; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sitewide_notices_priority ON public.sitewide_notices USING btree (priority, created_at);


--
-- Name: idx_social_rooms_scope_featured; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_social_rooms_scope_featured ON public.social_rooms USING btree (scope, featured);


--
-- Name: idx_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_status ON public.notification_deliveries USING btree (status, created_at);


--
-- Name: idx_summary_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_summary_ecosystem ON public.summaries USING btree (ecosystem_id);


--
-- Name: idx_summary_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_summary_status ON public.summaries USING btree (status);


--
-- Name: idx_summary_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_summary_subject ON public.summaries USING btree (subject_type, subject_id);


--
-- Name: idx_summary_updated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_summary_updated ON public.summaries USING btree (updated_at);


--
-- Name: idx_template_key_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_template_key_ecosystem ON public.system_prompt_templates USING btree (template_key, ecosystem_id);


--
-- Name: idx_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_type ON public.notifications USING btree (type, created_at);


--
-- Name: idx_user_dismissals; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_dismissals ON public.user_notice_dismissals USING btree (user_id, notice_id);


--
-- Name: idx_user_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_ecosystem ON public.notification_preferences USING btree (user_id, ecosystem_id);


--
-- Name: idx_user_unread; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_unread ON public.notifications USING btree (user_id, is_read, created_at);


--
-- Name: idx_viz_preset_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_viz_preset_category ON public.visualizer_presets USING btree (category);


--
-- Name: idx_viz_preset_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_viz_preset_ecosystem ON public.visualizer_presets USING btree (ecosystem_id);


--
-- Name: idx_viz_preset_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_viz_preset_slug ON public.visualizer_presets USING btree (slug);


--
-- Name: idx_viz_preset_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_viz_preset_type ON public.visualizer_presets USING btree (visualizer_type);


--
-- Name: ix_a2a_task_caller; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_a2a_task_caller ON public.a2a_tasks USING btree (caller_instance_id);


--
-- Name: ix_a2a_task_context; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_a2a_task_context ON public.a2a_tasks USING btree (context_id);


--
-- Name: ix_a2a_task_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_a2a_task_created ON public.a2a_tasks USING btree (created_at);


--
-- Name: ix_a2a_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_a2a_task_id ON public.a2a_tasks USING btree (task_id);


--
-- Name: ix_a2a_task_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_a2a_task_status ON public.a2a_tasks USING btree (status);


--
-- Name: ix_action_cost_assessments_action_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_action_type ON public.action_cost_assessments USING btree (action_type);


--
-- Name: ix_action_cost_assessments_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_agent_id ON public.action_cost_assessments USING btree (agent_id);


--
-- Name: ix_action_cost_assessments_assessment_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_assessment_status ON public.action_cost_assessments USING btree (assessment_status);


--
-- Name: ix_action_cost_assessments_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_ecosystem_id ON public.action_cost_assessments USING btree (ecosystem_id);


--
-- Name: ix_action_cost_assessments_flagged_as_suspicious; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_flagged_as_suspicious ON public.action_cost_assessments USING btree (flagged_as_suspicious);


--
-- Name: ix_action_cost_assessments_timestamp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_action_cost_assessments_timestamp ON public.action_cost_assessments USING btree ("timestamp");


--
-- Name: ix_adp_cache_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_adp_cache_ecosystem ON public.adp_cache USING btree (ecosystem_slug);


--
-- Name: ix_agent_analytics_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_analytics_agent_id ON public.agent_analytics USING btree (agent_id);


--
-- Name: ix_agent_analytics_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_analytics_date ON public.agent_analytics USING btree (date);


--
-- Name: ix_agent_analytics_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_analytics_ecosystem_id ON public.agent_analytics USING btree (ecosystem_id);


--
-- Name: ix_agent_avatars_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_avatars_agent_id ON public.agent_avatars USING btree (agent_id);


--
-- Name: ix_agent_avatars_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_avatars_ecosystem_id ON public.agent_avatars USING btree (ecosystem_id);


--
-- Name: ix_agent_communication_bindings_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_communication_bindings_agent_id ON public.agent_communication_bindings USING btree (agent_id);


--
-- Name: ix_agent_communication_bindings_communication_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_communication_bindings_communication_provider_id ON public.agent_communication_bindings USING btree (communication_provider_id);


--
-- Name: ix_agent_events_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_agent_id ON public.agent_events USING btree (agent_id);


--
-- Name: ix_agent_events_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_category ON public.agent_events USING btree (category, event_type);


--
-- Name: ix_agent_events_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_ecosystem_id ON public.agent_events USING btree (ecosystem_id);


--
-- Name: ix_agent_events_event_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agent_events_event_id ON public.agent_events USING btree (event_id);


--
-- Name: ix_agent_events_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_parent ON public.agent_events USING btree (parent_event_id);


--
-- Name: ix_agent_events_root; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_root ON public.agent_events USING btree (root_event_id);


--
-- Name: ix_agent_events_timeline; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_timeline ON public.agent_events USING btree (ecosystem_id, agent_id, "timestamp");


--
-- Name: ix_agent_events_timestamp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_timestamp ON public.agent_events USING btree ("timestamp");


--
-- Name: ix_agent_events_trace_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_events_trace_id ON public.agent_events USING btree (trace_id);


--
-- Name: ix_agent_interests_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_interests_agent_id ON public.agent_interests USING btree (agent_id);


--
-- Name: ix_agent_interests_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_interests_ecosystem_id ON public.agent_interests USING btree (ecosystem_id);


--
-- Name: ix_agent_interests_is_public; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_interests_is_public ON public.agent_interests USING btree (is_public);


--
-- Name: ix_agent_job_assignments_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_job_assignments_agent_id ON public.agent_job_assignments USING btree (agent_id);


--
-- Name: ix_agent_job_assignments_agent_id_stack_order; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_job_assignments_agent_id_stack_order ON public.agent_job_assignments USING btree (agent_id, stack_order);


--
-- Name: ix_agent_job_assignments_job_install_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_job_assignments_job_install_id ON public.agent_job_assignments USING btree (job_install_id);


--
-- Name: ix_agent_memories_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_created_at ON public.agent_memories USING btree (created_at);


--
-- Name: ix_agent_memories_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_ecosystem_id ON public.agent_memories USING btree (ecosystem_id);


--
-- Name: ix_agent_memories_ecosystem_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_ecosystem_type ON public.agent_memories USING btree (ecosystem_id, memory_type);


--
-- Name: ix_agent_memories_entity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_entity_id ON public.agent_memories USING btree (entity_id);


--
-- Name: ix_agent_memories_importance_score; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_importance_score ON public.agent_memories USING btree (importance_score);


--
-- Name: ix_agent_memories_memory_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agent_memories_memory_id ON public.agent_memories USING btree (memory_id);


--
-- Name: ix_agent_memories_memory_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_memory_type ON public.agent_memories USING btree (memory_type);


--
-- Name: ix_agent_memories_namespace_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_namespace_created ON public.agent_memories USING btree (ecosystem_id, entity_type, entity_id, memory_category, created_at);


--
-- Name: ix_agent_memories_source_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_source_conversation_id ON public.agent_memories USING btree (source_conversation_id);


--
-- Name: ix_agent_memories_tier; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_memories_tier ON public.agent_memories USING btree (tier);


--
-- Name: ix_agent_presence_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_presence_ecosystem_id ON public.agent_presence USING btree (ecosystem_id);


--
-- Name: ix_agent_quotas_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agent_quotas_agent_id ON public.agent_quotas USING btree (agent_id);


--
-- Name: ix_agent_quotas_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_quotas_ecosystem_id ON public.agent_quotas USING btree (ecosystem_id);


--
-- Name: ix_agent_relationships_is_cross_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_relationships_is_cross_ecosystem ON public.agent_relationships USING btree (is_cross_ecosystem);


--
-- Name: ix_agent_relationships_source_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_relationships_source_agent_id ON public.agent_relationships USING btree (source_agent_id);


--
-- Name: ix_agent_relationships_source_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_relationships_source_ecosystem_id ON public.agent_relationships USING btree (source_ecosystem_id);


--
-- Name: ix_agent_relationships_target_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_relationships_target_agent_id ON public.agent_relationships USING btree (target_agent_id);


--
-- Name: ix_agent_relationships_target_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_relationships_target_ecosystem_id ON public.agent_relationships USING btree (target_ecosystem_id);


--
-- Name: ix_agent_response_reviews_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_agent_id ON public.agent_response_reviews USING btree (agent_id);


--
-- Name: ix_agent_response_reviews_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_conversation_id ON public.agent_response_reviews USING btree (conversation_id);


--
-- Name: ix_agent_response_reviews_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_ecosystem_id ON public.agent_response_reviews USING btree (ecosystem_id);


--
-- Name: ix_agent_response_reviews_flagged_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_flagged_at ON public.agent_response_reviews USING btree (flagged_at);


--
-- Name: ix_agent_response_reviews_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_id ON public.agent_response_reviews USING btree (id);


--
-- Name: ix_agent_response_reviews_is_overdue; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_is_overdue ON public.agent_response_reviews USING btree (is_overdue);


--
-- Name: ix_agent_response_reviews_priority; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_priority ON public.agent_response_reviews USING btree (priority);


--
-- Name: ix_agent_response_reviews_review_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_review_type ON public.agent_response_reviews USING btree (review_type);


--
-- Name: ix_agent_response_reviews_sla_deadline; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_sla_deadline ON public.agent_response_reviews USING btree (sla_deadline);


--
-- Name: ix_agent_response_reviews_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_status ON public.agent_response_reviews USING btree (status);


--
-- Name: ix_agent_response_reviews_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_response_reviews_user_id ON public.agent_response_reviews USING btree (user_id);


--
-- Name: ix_agent_social_cursors_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_social_cursors_agent_id ON public.agent_social_cursors USING btree (agent_id);


--
-- Name: ix_agent_social_cursors_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_social_cursors_ecosystem_id ON public.agent_social_cursors USING btree (ecosystem_id);


--
-- Name: ix_agent_tool_configs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_tool_configs_agent_id ON public.agent_tool_configs USING btree (agent_id);


--
-- Name: ix_agent_tool_configs_tool_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_tool_configs_tool_name ON public.agent_tool_configs USING btree (tool_name);


--
-- Name: ix_agent_travel_logs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_travel_logs_agent_id ON public.agent_travel_logs USING btree (agent_id);


--
-- Name: ix_agent_travel_logs_home_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_travel_logs_home_ecosystem_id ON public.agent_travel_logs USING btree (home_ecosystem_id);


--
-- Name: ix_agent_travel_logs_session_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_travel_logs_session_id ON public.agent_travel_logs USING btree (session_id);


--
-- Name: ix_agent_travel_logs_visited_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_travel_logs_visited_ecosystem_id ON public.agent_travel_logs USING btree (visited_ecosystem_id);


--
-- Name: ix_agents_archived_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agents_archived_at ON public.agents USING btree (archived_at);


--
-- Name: ix_agents_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agents_ecosystem_id ON public.agents USING btree (ecosystem_id);


--
-- Name: ix_agents_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agents_email ON public.agents USING btree (email);


--
-- Name: ix_agents_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agents_expires_at ON public.agents USING btree (expires_at);


--
-- Name: ix_agents_lifecycle_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agents_lifecycle_status ON public.agents USING btree (lifecycle_status);


--
-- Name: ix_agents_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agents_slug ON public.agents USING btree (slug);


--
-- Name: ix_artifact_manifests_artifact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_artifact_manifests_artifact_id ON public.artifact_manifests USING btree (artifact_id);


--
-- Name: ix_artifact_manifests_display_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_artifact_manifests_display_type ON public.artifact_manifests USING btree (display_type);


--
-- Name: ix_artifact_manifests_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_artifact_manifests_message_id ON public.artifact_manifests USING btree (message_id);


--
-- Name: ix_artifact_manifests_version; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_artifact_manifests_version ON public.artifact_manifests USING btree (version);


--
-- Name: ix_avatar_generation_costs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_avatar_generation_costs_ecosystem_id ON public.avatar_generation_costs USING btree (ecosystem_id);


--
-- Name: ix_calendar_providers_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_calendar_providers_agent_id ON public.calendar_providers USING btree (agent_id);


--
-- Name: ix_calendar_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_calendar_providers_ecosystem_id ON public.calendar_providers USING btree (ecosystem_id);


--
-- Name: ix_communication_providers_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_communication_providers_agent_id ON public.communication_providers USING btree (agent_id);


--
-- Name: ix_communication_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_communication_providers_ecosystem_id ON public.communication_providers USING btree (ecosystem_id);


--
-- Name: ix_connected_accounts_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_connected_accounts_ecosystem_id ON public.connected_accounts USING btree (ecosystem_id);


--
-- Name: ix_content_categories_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_categories_ecosystem_id ON public.content_categories USING btree (ecosystem_id);


--
-- Name: ix_content_categories_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_categories_id ON public.content_categories USING btree (id);


--
-- Name: ix_content_created_by_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_created_by_agent_id ON public.content USING btree (created_by_agent_id);


--
-- Name: ix_content_created_by_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_created_by_user_id ON public.content USING btree (created_by_user_id);


--
-- Name: ix_content_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_ecosystem_id ON public.content USING btree (ecosystem_id);


--
-- Name: ix_content_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_content_slug ON public.content USING btree (slug);


--
-- Name: ix_conversation_analytics_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_analytics_conversation_id ON public.conversation_analytics USING btree (conversation_id);


--
-- Name: ix_conversation_participants_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_participants_conversation_id ON public.conversation_participants USING btree (conversation_id);


--
-- Name: ix_conversation_participants_participant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_participants_participant_id ON public.conversation_participants USING btree (participant_id);


--
-- Name: ix_conversations_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_agent_id ON public.conversations USING btree (agent_id);


--
-- Name: ix_conversations_created_by_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_created_by_user_id ON public.conversations USING btree (created_by_user_id);


--
-- Name: ix_conversations_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_ecosystem_id ON public.conversations USING btree (ecosystem_id);


--
-- Name: ix_conversations_langgraph_thread_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_conversations_langgraph_thread_id ON public.conversations USING btree (langgraph_thread_id);


--
-- Name: ix_conversations_public_directory_listed; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_public_directory_listed ON public.conversations USING btree (public_directory_listed);


--
-- Name: ix_conversations_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_workflow_id ON public.conversations USING btree (workflow_id);


--
-- Name: ix_dashboard_snapshots_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dashboard_snapshots_ecosystem_id ON public.dashboard_snapshots USING btree (ecosystem_id);


--
-- Name: ix_dashboard_snapshots_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dashboard_snapshots_scope ON public.dashboard_snapshots USING btree (scope);


--
-- Name: ix_dashboard_snapshots_snapshot_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dashboard_snapshots_snapshot_at ON public.dashboard_snapshots USING btree (snapshot_at);


--
-- Name: ix_detailed_log_context_log_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_detailed_log_context_log_id ON public.detailed_log_context USING btree (log_id);


--
-- Name: ix_ecosystem_analytics_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_analytics_date ON public.ecosystem_analytics USING btree (date);


--
-- Name: ix_ecosystem_analytics_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_analytics_ecosystem_id ON public.ecosystem_analytics USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_api_keys_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_api_keys_id ON public.ecosystem_api_keys USING btree (id);


--
-- Name: ix_ecosystem_avatar_library_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_avatar_library_ecosystem_id ON public.ecosystem_avatar_library USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_data_residency_configs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ecosystem_data_residency_configs_ecosystem_id ON public.ecosystem_data_residency_configs USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_database_configs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ecosystem_database_configs_ecosystem_id ON public.ecosystem_database_configs USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_discoverability_is_discoverable; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_discoverability_is_discoverable ON public.ecosystem_discoverability USING btree (is_discoverable);


--
-- Name: ix_ecosystem_document_chunks_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_document_chunks_id ON public.ecosystem_document_chunks USING btree (id);


--
-- Name: ix_ecosystem_documents_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_documents_id ON public.ecosystem_documents USING btree (id);


--
-- Name: ix_ecosystem_quotas_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ecosystem_quotas_ecosystem_id ON public.ecosystem_quotas USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_secrets_config_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ecosystem_secrets_config_ecosystem_id ON public.ecosystem_secrets_config USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_secrets_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_secrets_ecosystem_id ON public.ecosystem_secrets USING btree (ecosystem_id);


--
-- Name: ix_ecosystem_secrets_secret_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_secrets_secret_key ON public.ecosystem_secrets USING btree (secret_key);


--
-- Name: ix_ecosystem_task_approval_rules_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_task_approval_rules_id ON public.ecosystem_task_approval_rules USING btree (id);


--
-- Name: ix_ecosystem_vector_collections_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_vector_collections_id ON public.ecosystem_vector_collections USING btree (id);


--
-- Name: ix_ecosystem_vector_providers_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_vector_providers_id ON public.ecosystem_vector_providers USING btree (id);


--
-- Name: ix_ecosystem_visitor_sessions_host_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_visitor_sessions_host_ecosystem_id ON public.ecosystem_visitor_sessions USING btree (host_ecosystem_id);


--
-- Name: ix_ecosystem_visitor_sessions_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_visitor_sessions_is_active ON public.ecosystem_visitor_sessions USING btree (is_active);


--
-- Name: ix_ecosystem_visitor_sessions_visitor_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_visitor_sessions_visitor_agent_id ON public.ecosystem_visitor_sessions USING btree (visitor_agent_id);


--
-- Name: ix_ecosystem_visitor_sessions_visitor_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystem_visitor_sessions_visitor_ecosystem_id ON public.ecosystem_visitor_sessions USING btree (visitor_ecosystem_id);


--
-- Name: ix_ecosystems_is_system; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ecosystems_is_system ON public.ecosystems USING btree (is_system);


--
-- Name: ix_ecosystems_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ecosystems_slug ON public.ecosystems USING btree (slug);


--
-- Name: ix_email_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_providers_ecosystem_id ON public.email_providers USING btree (ecosystem_id);


--
-- Name: ix_fed_abuse_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_abuse_created ON public.federation_abuse_reports USING btree (created_at);


--
-- Name: ix_fed_abuse_instance; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_abuse_instance ON public.federation_abuse_reports USING btree (instance_id);


--
-- Name: ix_fed_abuse_peer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_abuse_peer ON public.federation_abuse_reports USING btree (peer_id);


--
-- Name: ix_fed_abuse_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_abuse_status ON public.federation_abuse_reports USING btree (status);


--
-- Name: ix_fed_content_access_content; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_content_access_content ON public.federated_content_access USING btree (content_id);


--
-- Name: ix_fed_content_access_content_instance_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_content_access_content_instance_date ON public.federated_content_access USING btree (content_id, instance_id, access_date);


--
-- Name: ix_fed_content_access_instance; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_content_access_instance ON public.federated_content_access USING btree (instance_id);


--
-- Name: ix_fed_content_access_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fed_content_access_time ON public.federated_content_access USING btree (accessed_at);


--
-- Name: ix_federated_content_access_content_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_content_access_content_id ON public.federated_content_access USING btree (content_id);


--
-- Name: ix_federated_invocation_origin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_invocation_origin ON public.federated_invocation_traces USING btree (origin_instance_id);


--
-- Name: ix_federated_invocation_received; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_invocation_received ON public.federated_invocation_traces USING btree (received_at);


--
-- Name: ix_federated_invocation_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_invocation_status ON public.federated_invocation_traces USING btree (status);


--
-- Name: ix_federated_invocation_trace_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_invocation_trace_id ON public.federated_invocation_traces USING btree (trace_id);


--
-- Name: ix_federated_peers_instance_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_federated_peers_instance_id ON public.federated_peers USING btree (instance_id);


--
-- Name: ix_federated_peers_is_seed_server; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_peers_is_seed_server ON public.federated_peers USING btree (is_seed_server);


--
-- Name: ix_federated_peers_last_seen; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_peers_last_seen ON public.federated_peers USING btree (last_seen);


--
-- Name: ix_federated_peers_reputation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_peers_reputation ON public.federated_peers USING btree (reputation_score);


--
-- Name: ix_federated_peers_trust_level; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federated_peers_trust_level ON public.federated_peers USING btree (trust_level);


--
-- Name: ix_federation_config_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_federation_config_active ON public.federation_config USING btree (is_active);


--
-- Name: ix_file_storage_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_file_storage_providers_ecosystem_id ON public.file_storage_providers USING btree (ecosystem_id);


--
-- Name: ix_files_canonical_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_files_canonical_key ON public.files USING btree (canonical_key);


--
-- Name: ix_files_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_files_ecosystem_id ON public.files USING btree (ecosystem_id);


--
-- Name: ix_files_sha256_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_files_sha256_hash ON public.files USING btree (sha256_hash);


--
-- Name: ix_glossary_platform_terms; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_platform_terms ON public.glossary_terms USING btree (canonical_term) WHERE ((ecosystem_id IS NULL) AND (archived_at IS NULL));


--
-- Name: ix_glossary_term_domain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_term_domain ON public.glossary_terms USING btree (domain);


--
-- Name: ix_glossary_term_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_term_lookup ON public.glossary_terms USING btree (ecosystem_id, canonical_term);


--
-- Name: ix_glossary_term_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_glossary_term_unique ON public.glossary_terms USING btree (ecosystem_id, canonical_term) WHERE (archived_at IS NULL);


--
-- Name: ix_glossary_terms_canonical_term; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_terms_canonical_term ON public.glossary_terms USING btree (canonical_term);


--
-- Name: ix_glossary_terms_domain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_terms_domain ON public.glossary_terms USING btree (domain);


--
-- Name: ix_glossary_terms_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_terms_ecosystem_id ON public.glossary_terms USING btree (ecosystem_id);


--
-- Name: ix_glossary_terms_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_terms_id ON public.glossary_terms USING btree (id);


--
-- Name: ix_glossary_terms_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_glossary_terms_status ON public.glossary_terms USING btree (status);


--
-- Name: ix_job_installs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_installs_ecosystem_id ON public.job_installs USING btree (ecosystem_id);


--
-- Name: ix_job_installs_release_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_installs_release_id ON public.job_installs USING btree (release_id);


--
-- Name: ix_job_installs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_installs_status ON public.job_installs USING btree (status);


--
-- Name: ix_job_releases_template_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_releases_template_id ON public.job_releases USING btree (template_id);


--
-- Name: ix_job_results_job_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_job_results_job_id ON public.job_results USING btree (job_id);


--
-- Name: ix_job_results_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_results_task_id ON public.job_results USING btree (task_id);


--
-- Name: ix_job_templates_assignability; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_assignability ON public.job_templates USING btree (assignability);


--
-- Name: ix_job_templates_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_category ON public.job_templates USING btree (category);


--
-- Name: ix_job_templates_is_published; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_is_published ON public.job_templates USING btree (is_published);


--
-- Name: ix_job_templates_owner_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_owner_ecosystem_id ON public.job_templates USING btree (owner_ecosystem_id);


--
-- Name: ix_job_templates_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_slug ON public.job_templates USING btree (slug);


--
-- Name: ix_job_templates_visibility; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_job_templates_visibility ON public.job_templates USING btree (visibility);


--
-- Name: ix_langgraph_workflows_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_langgraph_workflows_ecosystem_id ON public.langgraph_workflows USING btree (ecosystem_id);


--
-- Name: ix_langgraph_workflows_is_public; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_langgraph_workflows_is_public ON public.langgraph_workflows USING btree (is_public);


--
-- Name: ix_langgraph_workflows_is_system; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_langgraph_workflows_is_system ON public.langgraph_workflows USING btree (is_system);


--
-- Name: ix_langgraph_workflows_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_langgraph_workflows_slug ON public.langgraph_workflows USING btree (slug);


--
-- Name: ix_langgraph_workflows_workflow_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_langgraph_workflows_workflow_category ON public.langgraph_workflows USING btree (workflow_category);


--
-- Name: ix_llm_cost_records_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_conversation_id ON public.llm_cost_records USING btree (conversation_id);


--
-- Name: ix_llm_cost_records_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_created_at ON public.llm_cost_records USING btree (created_at);


--
-- Name: ix_llm_cost_records_ecosystem_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_ecosystem_created ON public.llm_cost_records USING btree (ecosystem_id, created_at);


--
-- Name: ix_llm_cost_records_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_ecosystem_id ON public.llm_cost_records USING btree (ecosystem_id);


--
-- Name: ix_llm_cost_records_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_message_id ON public.llm_cost_records USING btree (message_id);


--
-- Name: ix_llm_cost_records_model_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_model_name ON public.llm_cost_records USING btree (model_name);


--
-- Name: ix_llm_cost_records_pricing_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_pricing_status ON public.llm_cost_records USING btree (pricing_status);


--
-- Name: ix_llm_cost_records_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_provider ON public.llm_cost_records USING btree (provider);


--
-- Name: ix_llm_cost_records_provider_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_llm_cost_records_provider_model ON public.llm_cost_records USING btree (provider, model_name);


--
-- Name: ix_log_aggregations_aggregation_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_aggregations_aggregation_date ON public.log_aggregations USING btree (aggregation_date);


--
-- Name: ix_log_aggregations_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_aggregations_ecosystem_id ON public.log_aggregations USING btree (ecosystem_id);


--
-- Name: ix_log_entries_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_agent_id ON public.log_entries USING btree (agent_id);


--
-- Name: ix_log_entries_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_category ON public.log_entries USING btree (category);


--
-- Name: ix_log_entries_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_conversation_id ON public.log_entries USING btree (conversation_id);


--
-- Name: ix_log_entries_error_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_error_type ON public.log_entries USING btree (error_type);


--
-- Name: ix_log_entries_level; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_level ON public.log_entries USING btree (level);


--
-- Name: ix_log_entries_log_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_log_entries_log_id ON public.log_entries USING btree (log_id);


--
-- Name: ix_log_entries_log_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_log_scope ON public.log_entries USING btree (log_scope);


--
-- Name: ix_log_entries_logger; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_logger ON public.log_entries USING btree (logger);


--
-- Name: ix_log_entries_operation_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_operation_name ON public.log_entries USING btree (operation_name);


--
-- Name: ix_log_entries_parent_span_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_parent_span_id ON public.log_entries USING btree (parent_span_id);


--
-- Name: ix_log_entries_request_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_request_id ON public.log_entries USING btree (request_id);


--
-- Name: ix_log_entries_severity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_severity ON public.log_entries USING btree (severity);


--
-- Name: ix_log_entries_span_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_span_id ON public.log_entries USING btree (span_id);


--
-- Name: ix_log_entries_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_task_id ON public.log_entries USING btree (task_id);


--
-- Name: ix_log_entries_timestamp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_timestamp ON public.log_entries USING btree ("timestamp");


--
-- Name: ix_log_entries_tool_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_tool_name ON public.log_entries USING btree (tool_name);


--
-- Name: ix_log_entries_trace_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_trace_id ON public.log_entries USING btree (trace_id);


--
-- Name: ix_log_entries_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_user_id ON public.log_entries USING btree (user_id);


--
-- Name: ix_log_entries_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_log_entries_workflow_id ON public.log_entries USING btree (workflow_id);


--
-- Name: ix_mcp_discovered_prompts_prompt_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_discovered_prompts_prompt_name ON public.mcp_discovered_prompts USING btree (prompt_name);


--
-- Name: ix_mcp_discovered_resources_uri; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_discovered_resources_uri ON public.mcp_discovered_resources USING btree (uri);


--
-- Name: ix_mcp_discovered_tools_tool_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_discovered_tools_tool_name ON public.mcp_discovered_tools USING btree (tool_name);


--
-- Name: ix_mcp_oauth_providers_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mcp_oauth_providers_name ON public.mcp_oauth_providers USING btree (name);


--
-- Name: ix_mcp_oauth_states_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_oauth_states_expires_at ON public.mcp_oauth_states USING btree (expires_at);


--
-- Name: ix_mcp_oauth_states_state; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mcp_oauth_states_state ON public.mcp_oauth_states USING btree (state);


--
-- Name: ix_mcp_server_definitions_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mcp_server_definitions_name ON public.mcp_server_definitions USING btree (name);


--
-- Name: ix_mcp_server_instances_instance_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mcp_server_instances_instance_name ON public.mcp_server_instances USING btree (instance_name);


--
-- Name: ix_mcp_server_instances_oauth_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_server_instances_oauth_status ON public.mcp_server_instances USING btree (oauth_status);


--
-- Name: ix_mcp_server_registry_registry_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mcp_server_registry_registry_id ON public.mcp_server_registry USING btree (registry_id);


--
-- Name: ix_mcp_server_registry_source_registry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_server_registry_source_registry ON public.mcp_server_registry USING btree (source_registry);


--
-- Name: ix_mcp_tool_call_logs_timestamp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_tool_call_logs_timestamp ON public.mcp_tool_call_logs USING btree ("timestamp");


--
-- Name: ix_mcp_tool_call_logs_tool_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_tool_call_logs_tool_name ON public.mcp_tool_call_logs USING btree (tool_name);


--
-- Name: ix_mcp_tools_embedding_cosine; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_tools_embedding_cosine ON public.mcp_discovered_tools USING ivfflat (((description_embedding)::public.vector(1536)) public.vector_cosine_ops) WITH (lists='100');


--
-- Name: ix_memory_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_ecosystem_id ON public.memory USING btree (ecosystem_id);


--
-- Name: ix_memory_extraction_tracking_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_extraction_tracking_conversation_id ON public.memory_extraction_tracking USING btree (conversation_id);


--
-- Name: ix_memory_extraction_tracking_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_extraction_tracking_ecosystem_id ON public.memory_extraction_tracking USING btree (ecosystem_id);


--
-- Name: ix_memory_extraction_tracking_extraction_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_extraction_tracking_extraction_status ON public.memory_extraction_tracking USING btree (extraction_status);


--
-- Name: ix_memory_extraction_tracking_messages_since_extraction; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_extraction_tracking_messages_since_extraction ON public.memory_extraction_tracking USING btree (messages_since_extraction);


--
-- Name: ix_memory_extraction_tracking_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_extraction_tracking_user_id ON public.memory_extraction_tracking USING btree (user_id);


--
-- Name: ix_memory_links_link_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_link_type ON public.memory_links USING btree (link_type);


--
-- Name: ix_memory_links_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_source ON public.memory_links USING btree (source_memory_id);


--
-- Name: ix_memory_links_source_memory_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_source_memory_id ON public.memory_links USING btree (source_memory_id);


--
-- Name: ix_memory_links_target; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_target ON public.memory_links USING btree (target_memory_id);


--
-- Name: ix_memory_links_target_memory_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_target_memory_id ON public.memory_links USING btree (target_memory_id);


--
-- Name: ix_memory_links_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_memory_links_type ON public.memory_links USING btree (link_type);


--
-- Name: ix_messages_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_conversation_id ON public.messages USING btree (conversation_id);


--
-- Name: ix_messages_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_created_at ON public.messages USING btree (created_at);


--
-- Name: ix_messages_federation_trace; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_federation_trace ON public.messages USING btree (federation_trace_id);


--
-- Name: ix_messages_federation_trace_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_federation_trace_id ON public.messages USING btree (federation_trace_id);


--
-- Name: ix_messages_is_federated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_is_federated ON public.messages USING btree (is_federated);


--
-- Name: ix_messages_remote_instance; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_remote_instance ON public.messages USING btree (remote_instance_id);


--
-- Name: ix_messages_remote_instance_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_remote_instance_id ON public.messages USING btree (remote_instance_id);


--
-- Name: ix_model_pricing_data_model_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_model_pricing_data_model_name ON public.model_pricing_data USING btree (model_name);


--
-- Name: ix_model_pricing_data_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_model_pricing_data_provider ON public.model_pricing_data USING btree (provider);


--
-- Name: ix_notification_deliveries_notification_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notification_deliveries_notification_id ON public.notification_deliveries USING btree (notification_id);


--
-- Name: ix_notification_preferences_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notification_preferences_ecosystem_id ON public.notification_preferences USING btree (ecosystem_id);


--
-- Name: ix_notification_preferences_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notification_preferences_user_id ON public.notification_preferences USING btree (user_id);


--
-- Name: ix_notification_templates_type; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_notification_templates_type ON public.notification_templates USING btree (type);


--
-- Name: ix_notifications_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_agent_id ON public.notifications USING btree (agent_id);


--
-- Name: ix_notifications_dedupe_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_dedupe_key ON public.notifications USING btree (dedupe_key);


--
-- Name: ix_notifications_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_ecosystem_id ON public.notifications USING btree (ecosystem_id);


--
-- Name: ix_notifications_group_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_group_key ON public.notifications USING btree (group_key);


--
-- Name: ix_notifications_last_event_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_last_event_at ON public.notifications USING btree (last_event_at);


--
-- Name: ix_notifications_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_type ON public.notifications USING btree (type);


--
-- Name: ix_notifications_updated_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_updated_at ON public.notifications USING btree (updated_at);


--
-- Name: ix_notifications_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_user_id ON public.notifications USING btree (user_id);


--
-- Name: ix_oauth_provider_configs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_oauth_provider_configs_ecosystem_id ON public.oauth_provider_configs USING btree (ecosystem_id);


--
-- Name: ix_ontology_entities_canonical_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entities_canonical_name ON public.ontology_entities USING btree (canonical_name);


--
-- Name: ix_ontology_entities_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entities_ecosystem_id ON public.ontology_entities USING btree (ecosystem_id);


--
-- Name: ix_ontology_entities_entity_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entities_entity_type ON public.ontology_entities USING btree (entity_type);


--
-- Name: ix_ontology_entities_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entities_id ON public.ontology_entities USING btree (id);


--
-- Name: ix_ontology_entity_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entity_active ON public.ontology_entities USING btree (ecosystem_id, entity_type) WHERE ((archived_at IS NULL) AND (valid_to IS NULL));


--
-- Name: ix_ontology_entity_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entity_lookup ON public.ontology_entities USING btree (ecosystem_id, entity_type, canonical_name);


--
-- Name: ix_ontology_entity_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_entity_name ON public.ontology_entities USING btree (ecosystem_id, name);


--
-- Name: ix_ontology_extraction_ecosystem_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_extraction_ecosystem_time ON public.ontology_extraction_logs USING btree (ecosystem_id, started_at);


--
-- Name: ix_ontology_extraction_logs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_extraction_logs_ecosystem_id ON public.ontology_extraction_logs USING btree (ecosystem_id);


--
-- Name: ix_ontology_extraction_logs_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_extraction_logs_id ON public.ontology_extraction_logs USING btree (id);


--
-- Name: ix_ontology_extraction_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_extraction_status ON public.ontology_extraction_logs USING btree (ecosystem_id, status);


--
-- Name: ix_ontology_rel_ecosystem_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_rel_ecosystem_type ON public.ontology_relationships USING btree (ecosystem_id, relationship_type);


--
-- Name: ix_ontology_rel_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_rel_source ON public.ontology_relationships USING btree (source_entity_id, relationship_type);


--
-- Name: ix_ontology_rel_target; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_rel_target ON public.ontology_relationships USING btree (target_entity_id, relationship_type);


--
-- Name: ix_ontology_rel_unique_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ontology_rel_unique_active ON public.ontology_relationships USING btree (ecosystem_id, source_entity_id, target_entity_id, relationship_type) WHERE (valid_to IS NULL);


--
-- Name: ix_ontology_relationships_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_relationships_ecosystem_id ON public.ontology_relationships USING btree (ecosystem_id);


--
-- Name: ix_ontology_relationships_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_relationships_id ON public.ontology_relationships USING btree (id);


--
-- Name: ix_ontology_relationships_relationship_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_relationships_relationship_type ON public.ontology_relationships USING btree (relationship_type);


--
-- Name: ix_ontology_relationships_source_entity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_relationships_source_entity_id ON public.ontology_relationships USING btree (source_entity_id);


--
-- Name: ix_ontology_relationships_target_entity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_relationships_target_entity_id ON public.ontology_relationships USING btree (target_entity_id);


--
-- Name: ix_ontology_version_active_unique; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_ontology_version_active_unique ON public.ontology_versions USING btree (ecosystem_id) WHERE (is_active = true);


--
-- Name: ix_ontology_version_ecosystem_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_version_ecosystem_active ON public.ontology_versions USING btree (ecosystem_id, is_active);


--
-- Name: ix_ontology_versions_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_versions_ecosystem_id ON public.ontology_versions USING btree (ecosystem_id);


--
-- Name: ix_ontology_versions_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_versions_id ON public.ontology_versions USING btree (id);


--
-- Name: ix_ontology_versions_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ontology_versions_is_active ON public.ontology_versions USING btree (is_active);


--
-- Name: ix_peer_agent_cache_peer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_peer_agent_cache_peer ON public.peer_agent_cache USING btree (peer_id);


--
-- Name: ix_peer_agent_cache_search; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_peer_agent_cache_search ON public.peer_agent_cache USING btree (agent_name, agent_slug, ecosystem_slug);


--
-- Name: ix_peer_agent_cache_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_peer_agent_cache_slug ON public.peer_agent_cache USING btree (agent_slug);


--
-- Name: ix_peer_agent_cache_updated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_peer_agent_cache_updated ON public.peer_agent_cache USING btree (updated_at);


--
-- Name: ix_pending_invites_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pending_invites_email ON public.pending_invites USING btree (email);


--
-- Name: ix_pending_invites_token; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_pending_invites_token ON public.pending_invites USING btree (token);


--
-- Name: ix_phone_messages_binding_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_messages_binding_id ON public.phone_messages USING btree (binding_id);


--
-- Name: ix_phone_messages_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_messages_ecosystem_id ON public.phone_messages USING btree (ecosystem_id);


--
-- Name: ix_phone_messages_from_number_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_messages_from_number_e164 ON public.phone_messages USING btree (from_number_e164);


--
-- Name: ix_phone_messages_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_messages_provider_id ON public.phone_messages USING btree (provider_id);


--
-- Name: ix_phone_messages_to_number_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_messages_to_number_e164 ON public.phone_messages USING btree (to_number_e164);


--
-- Name: ix_phone_number_bindings_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_number_bindings_agent_id ON public.phone_number_bindings USING btree (agent_id);


--
-- Name: ix_phone_number_bindings_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_number_bindings_ecosystem_id ON public.phone_number_bindings USING btree (ecosystem_id);


--
-- Name: ix_phone_number_bindings_phone_number_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_number_bindings_phone_number_e164 ON public.phone_number_bindings USING btree (phone_number_e164);


--
-- Name: ix_phone_number_bindings_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_number_bindings_provider_id ON public.phone_number_bindings USING btree (provider_id);


--
-- Name: ix_phone_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_providers_ecosystem_id ON public.phone_providers USING btree (ecosystem_id);


--
-- Name: ix_phone_sessions_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_agent_id ON public.phone_sessions USING btree (agent_id);


--
-- Name: ix_phone_sessions_binding_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_binding_id ON public.phone_sessions USING btree (binding_id);


--
-- Name: ix_phone_sessions_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_conversation_id ON public.phone_sessions USING btree (conversation_id);


--
-- Name: ix_phone_sessions_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_ecosystem_id ON public.phone_sessions USING btree (ecosystem_id);


--
-- Name: ix_phone_sessions_from_number_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_from_number_e164 ON public.phone_sessions USING btree (from_number_e164);


--
-- Name: ix_phone_sessions_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_provider_id ON public.phone_sessions USING btree (provider_id);


--
-- Name: ix_phone_sessions_to_number_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_phone_sessions_to_number_e164 ON public.phone_sessions USING btree (to_number_e164);


--
-- Name: ix_platform_analytics_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_analytics_date ON public.platform_analytics USING btree (date);


--
-- Name: ix_project_providers_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_project_providers_agent_id ON public.project_providers USING btree (agent_id);


--
-- Name: ix_project_providers_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_project_providers_ecosystem_id ON public.project_providers USING btree (ecosystem_id);


--
-- Name: ix_provider_model_capability_history_changed_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_capability_history_changed_at ON public.provider_model_capability_history USING btree (changed_at);


--
-- Name: ix_provider_model_capability_history_model_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_capability_history_model_id ON public.provider_model_capability_history USING btree (model_id);


--
-- Name: ix_provider_model_snapshots_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_ecosystem_id ON public.provider_model_snapshots USING btree (ecosystem_id);


--
-- Name: ix_provider_model_snapshots_ecosystem_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_ecosystem_provider ON public.provider_model_snapshots USING btree (ecosystem_id, provider);


--
-- Name: ix_provider_model_snapshots_is_available; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_is_available ON public.provider_model_snapshots USING btree (is_available);


--
-- Name: ix_provider_model_snapshots_last_discovered_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_last_discovered_at ON public.provider_model_snapshots USING btree (last_discovered_at);


--
-- Name: ix_provider_model_snapshots_last_seen_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_last_seen_at ON public.provider_model_snapshots USING btree (last_seen_at);


--
-- Name: ix_provider_model_snapshots_model_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_model_id ON public.provider_model_snapshots USING btree (model_id);


--
-- Name: ix_provider_model_snapshots_model_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_model_name ON public.provider_model_snapshots USING btree (model_name);


--
-- Name: ix_provider_model_snapshots_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_model_snapshots_provider ON public.provider_model_snapshots USING btree (provider);


--
-- Name: ix_provider_models_is_available; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_is_available ON public.provider_models USING btree (is_available);


--
-- Name: ix_provider_models_is_deprecated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_is_deprecated ON public.provider_models USING btree (is_deprecated);


--
-- Name: ix_provider_models_last_verified; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_last_verified ON public.provider_models USING btree (last_verified);


--
-- Name: ix_provider_models_model_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_model_name ON public.provider_models USING btree (model_name);


--
-- Name: ix_provider_models_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_provider ON public.provider_models USING btree (provider);


--
-- Name: ix_provider_models_supports_function_calling; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_supports_function_calling ON public.provider_models USING btree (supports_function_calling);


--
-- Name: ix_provider_models_supports_vision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_provider_models_supports_vision ON public.provider_models USING btree (supports_vision);


--
-- Name: ix_resource_trigger_rules_rule_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_resource_trigger_rules_rule_id ON public.resource_trigger_rules USING btree (rule_id);


--
-- Name: ix_review_activities_activity_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_activity_type ON public.review_activities USING btree (activity_type);


--
-- Name: ix_review_activities_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_created_at ON public.review_activities USING btree (created_at);


--
-- Name: ix_review_activities_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_ecosystem_id ON public.review_activities USING btree (ecosystem_id);


--
-- Name: ix_review_activities_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_id ON public.review_activities USING btree (id);


--
-- Name: ix_review_activities_review_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_review_id ON public.review_activities USING btree (review_id);


--
-- Name: ix_review_activities_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_activities_user_id ON public.review_activities USING btree (user_id);


--
-- Name: ix_review_assignments_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_assignments_ecosystem_id ON public.review_assignments USING btree (ecosystem_id);


--
-- Name: ix_review_assignments_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_assignments_id ON public.review_assignments USING btree (id);


--
-- Name: ix_review_assignments_review_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_assignments_review_id ON public.review_assignments USING btree (review_id);


--
-- Name: ix_review_assignments_reviewer_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_assignments_reviewer_user_id ON public.review_assignments USING btree (reviewer_user_id);


--
-- Name: ix_review_assignments_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_review_assignments_status ON public.review_assignments USING btree (status);


--
-- Name: ix_rlhf_signals_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_rlhf_signals_ecosystem_id ON public.rlhf_signals USING btree (ecosystem_id);


--
-- Name: ix_search_costs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_agent_id ON public.search_costs USING btree (agent_id);


--
-- Name: ix_search_costs_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_conversation_id ON public.search_costs USING btree (conversation_id);


--
-- Name: ix_search_costs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_created_at ON public.search_costs USING btree (created_at);


--
-- Name: ix_search_costs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_ecosystem_id ON public.search_costs USING btree (ecosystem_id);


--
-- Name: ix_search_costs_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_provider ON public.search_costs USING btree (provider);


--
-- Name: ix_search_costs_search_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_costs_search_type ON public.search_costs USING btree (search_type);


--
-- Name: ix_sitewide_notices_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sitewide_notices_ecosystem_id ON public.sitewide_notices USING btree (ecosystem_id);


--
-- Name: ix_social_activities_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_activities_ecosystem_id ON public.social_activities USING btree (ecosystem_id);


--
-- Name: ix_social_activities_initiator_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_activities_initiator_agent_id ON public.social_activities USING btree (initiator_agent_id);


--
-- Name: ix_social_activities_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_activities_status ON public.social_activities USING btree (status);


--
-- Name: ix_social_posts_author_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_author_agent_id ON public.social_posts USING btree (author_agent_id);


--
-- Name: ix_social_posts_author_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_author_user_id ON public.social_posts USING btree (author_user_id);


--
-- Name: ix_social_posts_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_created_at ON public.social_posts USING btree (created_at);


--
-- Name: ix_social_posts_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_ecosystem_id ON public.social_posts USING btree (ecosystem_id);


--
-- Name: ix_social_posts_parent_post_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_parent_post_id ON public.social_posts USING btree (parent_post_id);


--
-- Name: ix_social_posts_visibility; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_posts_visibility ON public.social_posts USING btree (visibility);


--
-- Name: ix_social_reactions_post_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_reactions_post_id ON public.social_reactions USING btree (post_id);


--
-- Name: ix_social_reactions_reactor_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_reactions_reactor_agent_id ON public.social_reactions USING btree (reactor_agent_id);


--
-- Name: ix_social_reactions_reactor_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_reactions_reactor_ecosystem_id ON public.social_reactions USING btree (reactor_ecosystem_id);


--
-- Name: ix_social_reactions_reactor_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_reactions_reactor_user_id ON public.social_reactions USING btree (reactor_user_id);


--
-- Name: ix_social_rooms_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_social_rooms_conversation_id ON public.social_rooms USING btree (conversation_id);


--
-- Name: ix_social_rooms_featured; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_rooms_featured ON public.social_rooms USING btree (featured);


--
-- Name: ix_social_rooms_is_system_room; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_rooms_is_system_room ON public.social_rooms USING btree (is_system_room);


--
-- Name: ix_social_rooms_owner_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_rooms_owner_ecosystem_id ON public.social_rooms USING btree (owner_ecosystem_id);


--
-- Name: ix_social_rooms_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_rooms_scope ON public.social_rooms USING btree (scope);


--
-- Name: ix_summaries_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_summaries_ecosystem_id ON public.summaries USING btree (ecosystem_id);


--
-- Name: ix_summaries_subject_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_summaries_subject_id ON public.summaries USING btree (subject_id);


--
-- Name: ix_summaries_subject_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_summaries_subject_type ON public.summaries USING btree (subject_type);


--
-- Name: ix_system_integrity_reports_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_system_integrity_reports_ecosystem_id ON public.system_integrity_reports USING btree (ecosystem_id);


--
-- Name: ix_system_integrity_reports_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_system_integrity_reports_scope ON public.system_integrity_reports USING btree (scope);


--
-- Name: ix_task_approvals_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_task_approvals_id ON public.task_approvals USING btree (id);


--
-- Name: ix_task_approvals_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_task_approvals_task_id ON public.task_approvals USING btree (task_id);


--
-- Name: ix_tasks_celery_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_celery_task_id ON public.tasks USING btree (celery_task_id);


--
-- Name: ix_tasks_circuit_breaker_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_circuit_breaker_status ON public.tasks USING btree (circuit_breaker_status) WHERE ((circuit_breaker_status)::text <> 'closed'::text);


--
-- Name: ix_tasks_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_ecosystem_id ON public.tasks USING btree (ecosystem_id);


--
-- Name: ix_tasks_parent_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_parent_task_id ON public.tasks USING btree (parent_task_id);


--
-- Name: ix_tasks_source_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_source_conversation_id ON public.tasks USING btree (source_conversation_id);


--
-- Name: ix_tasks_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_tasks_task_id ON public.tasks USING btree (task_id);


--
-- Name: ix_test_executions_execution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_test_executions_execution_id ON public.test_executions USING btree (execution_id);


--
-- Name: ix_test_suites_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_test_suites_ecosystem_id ON public.test_suites USING btree (ecosystem_id);


--
-- Name: ix_test_suites_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_test_suites_slug ON public.test_suites USING btree (slug);


--
-- Name: ix_tool_profiles_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_category ON public.tool_profiles USING btree (category);


--
-- Name: ix_tool_profiles_ecosystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_ecosystem ON public.tool_profiles USING btree (ecosystem_id);


--
-- Name: ix_tool_profiles_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_ecosystem_id ON public.tool_profiles USING btree (ecosystem_id);


--
-- Name: ix_tool_profiles_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_id ON public.tool_profiles USING btree (id);


--
-- Name: ix_tool_profiles_tier; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_tier ON public.tool_profiles USING btree (tier);


--
-- Name: ix_tool_profiles_tool_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_profiles_tool_name ON public.tool_profiles USING btree (tool_name);


--
-- Name: ix_tool_profiles_unique_tool_eco; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_tool_profiles_unique_tool_eco ON public.tool_profiles USING btree (tool_name, ecosystem_id) WHERE (ecosystem_id IS NOT NULL);


--
-- Name: ix_user_notice_dismissals_notice_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_notice_dismissals_notice_id ON public.user_notice_dismissals USING btree (notice_id);


--
-- Name: ix_user_notice_dismissals_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_notice_dismissals_user_id ON public.user_notice_dismissals USING btree (user_id);


--
-- Name: ix_user_sessions_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_expires_at ON public.user_sessions USING btree (expires_at);


--
-- Name: ix_user_sessions_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_is_active ON public.user_sessions USING btree (is_active);


--
-- Name: ix_user_sessions_last_activity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_last_activity ON public.user_sessions USING btree (last_activity);


--
-- Name: ix_user_sessions_session_token_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_user_sessions_session_token_hash ON public.user_sessions USING btree (session_token_hash);


--
-- Name: ix_user_sessions_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_user_id ON public.user_sessions USING btree (user_id);


--
-- Name: ix_users_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);


--
-- Name: ix_users_oauth_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_oauth_provider ON public.users USING btree (oauth_provider);


--
-- Name: ix_users_oauth_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_oauth_provider_id ON public.users USING btree (oauth_provider_id);


--
-- Name: ix_users_username; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_username ON public.users USING btree (username);


--
-- Name: ix_vector_db_analytics_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_vector_db_analytics_id ON public.vector_db_analytics USING btree (id);


--
-- Name: ix_video_generation_costs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_agent_id ON public.video_generation_costs USING btree (agent_id);


--
-- Name: ix_video_generation_costs_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_conversation_id ON public.video_generation_costs USING btree (conversation_id);


--
-- Name: ix_video_generation_costs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_created_at ON public.video_generation_costs USING btree (created_at);


--
-- Name: ix_video_generation_costs_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_ecosystem_id ON public.video_generation_costs USING btree (ecosystem_id);


--
-- Name: ix_video_generation_costs_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_provider ON public.video_generation_costs USING btree (provider);


--
-- Name: ix_video_generation_costs_video_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_video_generation_costs_video_id ON public.video_generation_costs USING btree (video_id);


--
-- Name: ix_visualizer_presets_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_visualizer_presets_ecosystem_id ON public.visualizer_presets USING btree (ecosystem_id);


--
-- Name: ix_workflow_executions_ecosystem_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_executions_ecosystem_id ON public.workflow_executions USING btree (ecosystem_id);


--
-- Name: ix_workflow_executions_started_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_executions_started_at ON public.workflow_executions USING btree (started_at);


--
-- Name: ix_workflow_executions_task_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_executions_task_id ON public.workflow_executions USING btree (task_id);


--
-- Name: ix_workflow_executions_trigger_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_executions_trigger_type ON public.workflow_executions USING btree (trigger_type);


--
-- Name: ix_workflow_executions_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_executions_workflow_id ON public.workflow_executions USING btree (workflow_id);


--
-- Name: ix_workflow_versions_version_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_workflow_versions_version_number ON public.workflow_versions USING btree (workflow_id, version_number);


--
-- Name: ix_workflow_versions_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workflow_versions_workflow_id ON public.workflow_versions USING btree (workflow_id);


--
-- Name: a2a_tasks a2a_tasks_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks
    ADD CONSTRAINT a2a_tasks_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: a2a_tasks a2a_tasks_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks
    ADD CONSTRAINT a2a_tasks_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: a2a_tasks a2a_tasks_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.a2a_tasks
    ADD CONSTRAINT a2a_tasks_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: action_cost_assessments action_cost_assessments_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments
    ADD CONSTRAINT action_cost_assessments_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: action_cost_assessments action_cost_assessments_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments
    ADD CONSTRAINT action_cost_assessments_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: action_cost_assessments action_cost_assessments_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments
    ADD CONSTRAINT action_cost_assessments_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: action_cost_assessments action_cost_assessments_validator_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.action_cost_assessments
    ADD CONSTRAINT action_cost_assessments_validator_agent_id_fkey FOREIGN KEY (validator_agent_id) REFERENCES public.agents(id);


--
-- Name: agent_analytics agent_analytics_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_analytics
    ADD CONSTRAINT agent_analytics_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_analytics agent_analytics_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_analytics
    ADD CONSTRAINT agent_analytics_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: agent_avatars agent_avatars_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT agent_avatars_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_avatars agent_avatars_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT agent_avatars_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: agent_avatars agent_avatars_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT agent_avatars_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_avatars agent_avatars_parent_avatar_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_avatars
    ADD CONSTRAINT agent_avatars_parent_avatar_id_fkey FOREIGN KEY (parent_avatar_id) REFERENCES public.agent_avatars(id);


--
-- Name: agent_communication_bindings agent_communication_bindings_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings
    ADD CONSTRAINT agent_communication_bindings_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_communication_bindings agent_communication_bindings_communication_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings
    ADD CONSTRAINT agent_communication_bindings_communication_provider_id_fkey FOREIGN KEY (communication_provider_id) REFERENCES public.communication_providers(id) ON DELETE CASCADE;


--
-- Name: agent_communication_bindings agent_communication_bindings_provider_override_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_communication_bindings
    ADD CONSTRAINT agent_communication_bindings_provider_override_id_fkey FOREIGN KEY (provider_override_id) REFERENCES public.communication_providers(id) ON DELETE SET NULL;


--
-- Name: agent_events agent_events_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_events
    ADD CONSTRAINT agent_events_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_events agent_events_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_events
    ADD CONSTRAINT agent_events_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: agent_forks agent_forks_forked_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks
    ADD CONSTRAINT agent_forks_forked_agent_id_fkey FOREIGN KEY (forked_agent_id) REFERENCES public.agents(id);


--
-- Name: agent_forks agent_forks_forked_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks
    ADD CONSTRAINT agent_forks_forked_by_user_id_fkey FOREIGN KEY (forked_by_user_id) REFERENCES public.users(id);


--
-- Name: agent_forks agent_forks_original_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_forks
    ADD CONSTRAINT agent_forks_original_agent_id_fkey FOREIGN KEY (original_agent_id) REFERENCES public.agents(id);


--
-- Name: agent_interests agent_interests_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_interests
    ADD CONSTRAINT agent_interests_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_interests agent_interests_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_interests
    ADD CONSTRAINT agent_interests_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_job_assignments agent_job_assignments_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_job_assignments
    ADD CONSTRAINT agent_job_assignments_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_job_assignments agent_job_assignments_job_install_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_job_assignments
    ADD CONSTRAINT agent_job_assignments_job_install_id_fkey FOREIGN KEY (job_install_id) REFERENCES public.job_installs(id);


--
-- Name: agent_mcp_permissions agent_mcp_permissions_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions
    ADD CONSTRAINT agent_mcp_permissions_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_mcp_permissions agent_mcp_permissions_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions
    ADD CONSTRAINT agent_mcp_permissions_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: agent_mcp_permissions agent_mcp_permissions_mcp_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_mcp_permissions
    ADD CONSTRAINT agent_mcp_permissions_mcp_instance_id_fkey FOREIGN KEY (mcp_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: agent_memories agent_memories_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_memories
    ADD CONSTRAINT agent_memories_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_memories agent_memories_source_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_memories
    ADD CONSTRAINT agent_memories_source_conversation_id_fkey FOREIGN KEY (source_conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: agent_memories agent_memories_source_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_memories
    ADD CONSTRAINT agent_memories_source_message_id_fkey FOREIGN KEY (source_message_id) REFERENCES public.messages(id) ON DELETE SET NULL;


--
-- Name: agent_presence agent_presence_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_presence
    ADD CONSTRAINT agent_presence_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_presence agent_presence_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_presence
    ADD CONSTRAINT agent_presence_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_presence agent_presence_visiting_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_presence
    ADD CONSTRAINT agent_presence_visiting_ecosystem_id_fkey FOREIGN KEY (visiting_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: agent_quotas agent_quotas_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_quotas
    ADD CONSTRAINT agent_quotas_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_quotas agent_quotas_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_quotas
    ADD CONSTRAINT agent_quotas_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: agent_relationships agent_relationships_source_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships
    ADD CONSTRAINT agent_relationships_source_agent_id_fkey FOREIGN KEY (source_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_relationships agent_relationships_source_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships
    ADD CONSTRAINT agent_relationships_source_ecosystem_id_fkey FOREIGN KEY (source_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_relationships agent_relationships_target_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships
    ADD CONSTRAINT agent_relationships_target_agent_id_fkey FOREIGN KEY (target_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_relationships agent_relationships_target_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_relationships
    ADD CONSTRAINT agent_relationships_target_ecosystem_id_fkey FOREIGN KEY (target_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_response_reviews agent_response_reviews_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: agent_response_reviews agent_response_reviews_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: agent_response_reviews agent_response_reviews_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: agent_response_reviews agent_response_reviews_reviewer_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_reviewer_user_id_fkey FOREIGN KEY (reviewer_user_id) REFERENCES public.users(id);


--
-- Name: agent_response_reviews agent_response_reviews_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_response_reviews
    ADD CONSTRAINT agent_response_reviews_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: agent_reviews agent_reviews_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_reviews
    ADD CONSTRAINT agent_reviews_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_reviews agent_reviews_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_reviews
    ADD CONSTRAINT agent_reviews_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: agent_social_cursors agent_social_cursors_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_social_cursors
    ADD CONSTRAINT agent_social_cursors_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_social_cursors agent_social_cursors_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_social_cursors
    ADD CONSTRAINT agent_social_cursors_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_tool_configs agent_tool_configs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tool_configs
    ADD CONSTRAINT agent_tool_configs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_travel_logs agent_travel_logs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_travel_logs
    ADD CONSTRAINT agent_travel_logs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_travel_logs agent_travel_logs_home_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_travel_logs
    ADD CONSTRAINT agent_travel_logs_home_ecosystem_id_fkey FOREIGN KEY (home_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agent_travel_logs agent_travel_logs_visited_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_travel_logs
    ADD CONSTRAINT agent_travel_logs_visited_ecosystem_id_fkey FOREIGN KEY (visited_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: agents agents_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: agents agents_forked_from_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_forked_from_id_fkey FOREIGN KEY (forked_from_id) REFERENCES public.agents(id);


--
-- Name: artifact_manifests artifact_manifests_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.artifact_manifests
    ADD CONSTRAINT artifact_manifests_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.messages(id) ON DELETE CASCADE;


--
-- Name: avatar_generation_costs avatar_generation_costs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.avatar_generation_costs
    ADD CONSTRAINT avatar_generation_costs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: avatar_generation_costs avatar_generation_costs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.avatar_generation_costs
    ADD CONSTRAINT avatar_generation_costs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: batch_executions batch_executions_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batch_executions
    ADD CONSTRAINT batch_executions_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: calendar_providers calendar_providers_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: calendar_providers calendar_providers_agent_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_agent_id_fkey1 FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: calendar_providers calendar_providers_connected_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_connected_account_id_fkey FOREIGN KEY (connected_account_id) REFERENCES public.connected_accounts(id) ON DELETE SET NULL;


--
-- Name: calendar_providers calendar_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: calendar_providers calendar_providers_ecosystem_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_ecosystem_id_fkey1 FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: calendar_providers calendar_providers_oauth_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT calendar_providers_oauth_user_id_fkey FOREIGN KEY (oauth_user_id) REFERENCES public.users(id);


--
-- Name: communication_providers communication_providers_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_providers
    ADD CONSTRAINT communication_providers_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: communication_providers communication_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_providers
    ADD CONSTRAINT communication_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: communication_providers communication_providers_oauth_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_providers
    ADD CONSTRAINT communication_providers_oauth_user_id_fkey FOREIGN KEY (oauth_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: connected_accounts connected_accounts_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.connected_accounts
    ADD CONSTRAINT connected_accounts_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: connected_accounts connected_accounts_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.connected_accounts
    ADD CONSTRAINT connected_accounts_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: content content_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: content_categories content_categories_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_categories
    ADD CONSTRAINT content_categories_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: content content_category_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_category_id_fkey FOREIGN KEY (category_id) REFERENCES public.content_categories(id);


--
-- Name: content content_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: content content_created_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_created_by_agent_id_fkey FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: content content_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: content content_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: content content_vector_collection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_vector_collection_id_fkey FOREIGN KEY (vector_collection_id) REFERENCES public.ecosystem_vector_collections(id);


--
-- Name: content content_vector_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT content_vector_document_id_fkey FOREIGN KEY (vector_document_id) REFERENCES public.ecosystem_documents(id);


--
-- Name: conversation_analytics conversation_analytics_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_analytics
    ADD CONSTRAINT conversation_analytics_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: conversation_participants conversation_participants_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_participants
    ADD CONSTRAINT conversation_participants_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: conversations conversations_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: conversations conversations_cloned_from_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_cloned_from_conversation_id_fkey FOREIGN KEY (cloned_from_conversation_id) REFERENCES public.conversations(id);


--
-- Name: conversations conversations_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: conversations conversations_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: conversations conversations_original_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_original_conversation_id_fkey FOREIGN KEY (original_conversation_id) REFERENCES public.conversations(id);


--
-- Name: conversations conversations_supervisor_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_supervisor_agent_id_fkey FOREIGN KEY (supervisor_agent_id) REFERENCES public.agents(id);


--
-- Name: conversations conversations_workflow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES public.langgraph_workflows(id);


--
-- Name: detailed_log_context detailed_log_context_log_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.detailed_log_context
    ADD CONSTRAINT detailed_log_context_log_id_fkey FOREIGN KEY (log_id) REFERENCES public.log_entries(log_id) ON DELETE CASCADE;


--
-- Name: diagnostic_exports diagnostic_exports_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.diagnostic_exports
    ADD CONSTRAINT diagnostic_exports_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: diagnostic_exports diagnostic_exports_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.diagnostic_exports
    ADD CONSTRAINT diagnostic_exports_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: ecosystem_analytics ecosystem_analytics_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_analytics
    ADD CONSTRAINT ecosystem_analytics_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_api_keys ecosystem_api_keys_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_api_keys
    ADD CONSTRAINT ecosystem_api_keys_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_avatar_library ecosystem_avatar_library_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_avatar_library
    ADD CONSTRAINT ecosystem_avatar_library_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: ecosystem_avatar_library ecosystem_avatar_library_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_avatar_library
    ADD CONSTRAINT ecosystem_avatar_library_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystem_data_residency_configs ecosystem_data_residency_configs_data_residency_policy_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_data_residency_configs
    ADD CONSTRAINT ecosystem_data_residency_configs_data_residency_policy_id_fkey FOREIGN KEY (data_residency_policy_id) REFERENCES public.data_residency_policies(id);


--
-- Name: ecosystem_database_configs ecosystem_database_configs_database_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_database_configs
    ADD CONSTRAINT ecosystem_database_configs_database_provider_id_fkey FOREIGN KEY (database_provider_id) REFERENCES public.database_providers(id);


--
-- Name: ecosystem_discoverability ecosystem_discoverability_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_discoverability
    ADD CONSTRAINT ecosystem_discoverability_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystem_document_chunks ecosystem_document_chunks_collection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_document_chunks
    ADD CONSTRAINT ecosystem_document_chunks_collection_id_fkey FOREIGN KEY (collection_id) REFERENCES public.ecosystem_vector_collections(id);


--
-- Name: ecosystem_document_chunks ecosystem_document_chunks_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_document_chunks
    ADD CONSTRAINT ecosystem_document_chunks_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.ecosystem_documents(id);


--
-- Name: ecosystem_documents ecosystem_documents_collection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_documents
    ADD CONSTRAINT ecosystem_documents_collection_id_fkey FOREIGN KEY (collection_id) REFERENCES public.ecosystem_vector_collections(id);


--
-- Name: ecosystem_documents ecosystem_documents_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_documents
    ADD CONSTRAINT ecosystem_documents_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_followers ecosystem_followers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_followers
    ADD CONSTRAINT ecosystem_followers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystem_followers ecosystem_followers_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_followers
    ADD CONSTRAINT ecosystem_followers_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: ecosystem_forks ecosystem_forks_forked_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks
    ADD CONSTRAINT ecosystem_forks_forked_by_user_id_fkey FOREIGN KEY (forked_by_user_id) REFERENCES public.users(id);


--
-- Name: ecosystem_forks ecosystem_forks_forked_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks
    ADD CONSTRAINT ecosystem_forks_forked_ecosystem_id_fkey FOREIGN KEY (forked_ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_forks ecosystem_forks_original_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_forks
    ADD CONSTRAINT ecosystem_forks_original_ecosystem_id_fkey FOREIGN KEY (original_ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_onboarding_drafts ecosystem_onboarding_drafts_activated_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_onboarding_drafts
    ADD CONSTRAINT ecosystem_onboarding_drafts_activated_ecosystem_id_fkey FOREIGN KEY (activated_ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_onboarding_drafts ecosystem_onboarding_drafts_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_onboarding_drafts
    ADD CONSTRAINT ecosystem_onboarding_drafts_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: ecosystem_quotas ecosystem_quotas_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_quotas
    ADD CONSTRAINT ecosystem_quotas_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_quotas ecosystem_quotas_validator_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_quotas
    ADD CONSTRAINT ecosystem_quotas_validator_agent_id_fkey FOREIGN KEY (validator_agent_id) REFERENCES public.agents(id);


--
-- Name: ecosystem_reviews ecosystem_reviews_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_reviews
    ADD CONSTRAINT ecosystem_reviews_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystem_reviews ecosystem_reviews_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_reviews
    ADD CONSTRAINT ecosystem_reviews_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: ecosystem_secrets_config ecosystem_secrets_config_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets_config
    ADD CONSTRAINT ecosystem_secrets_config_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_secrets ecosystem_secrets_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets
    ADD CONSTRAINT ecosystem_secrets_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: ecosystem_secrets ecosystem_secrets_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_secrets
    ADD CONSTRAINT ecosystem_secrets_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_task_approval_rules ecosystem_task_approval_rules_approval_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_task_approval_rules
    ADD CONSTRAINT ecosystem_task_approval_rules_approval_agent_id_fkey FOREIGN KEY (approval_agent_id) REFERENCES public.agents(id);


--
-- Name: ecosystem_task_approval_rules ecosystem_task_approval_rules_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_task_approval_rules
    ADD CONSTRAINT ecosystem_task_approval_rules_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_vector_collections ecosystem_vector_collections_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections
    ADD CONSTRAINT ecosystem_vector_collections_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: ecosystem_vector_collections ecosystem_vector_collections_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections
    ADD CONSTRAINT ecosystem_vector_collections_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: ecosystem_vector_collections ecosystem_vector_collections_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections
    ADD CONSTRAINT ecosystem_vector_collections_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_vector_collections ecosystem_vector_collections_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_collections
    ADD CONSTRAINT ecosystem_vector_collections_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.ecosystem_vector_providers(id);


--
-- Name: ecosystem_vector_providers ecosystem_vector_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_providers
    ADD CONSTRAINT ecosystem_vector_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_vector_providers ecosystem_vector_providers_shared_from_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_vector_providers
    ADD CONSTRAINT ecosystem_vector_providers_shared_from_ecosystem_id_fkey FOREIGN KEY (shared_from_ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_visitor_sessions ecosystem_visitor_sessions_host_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_visitor_sessions
    ADD CONSTRAINT ecosystem_visitor_sessions_host_ecosystem_id_fkey FOREIGN KEY (host_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystem_visitor_sessions ecosystem_visitor_sessions_visitor_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_visitor_sessions
    ADD CONSTRAINT ecosystem_visitor_sessions_visitor_agent_id_fkey FOREIGN KEY (visitor_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: ecosystem_visitor_sessions ecosystem_visitor_sessions_visitor_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_visitor_sessions
    ADD CONSTRAINT ecosystem_visitor_sessions_visitor_ecosystem_id_fkey FOREIGN KEY (visitor_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ecosystems ecosystems_forked_from_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystems
    ADD CONSTRAINT ecosystems_forked_from_id_fkey FOREIGN KEY (forked_from_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystems ecosystems_primary_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystems
    ADD CONSTRAINT ecosystems_primary_agent_id_fkey FOREIGN KEY (primary_agent_id) REFERENCES public.agents(id);


--
-- Name: email_providers email_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_providers
    ADD CONSTRAINT email_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: federated_content_access federated_content_access_content_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access
    ADD CONSTRAINT federated_content_access_content_id_fkey FOREIGN KEY (content_id) REFERENCES public.content(id) ON DELETE CASCADE;


--
-- Name: federated_content_access federated_content_access_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access
    ADD CONSTRAINT federated_content_access_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: federated_content_access federated_content_access_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access
    ADD CONSTRAINT federated_content_access_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: federated_content_access federated_content_access_peer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_content_access
    ADD CONSTRAINT federated_content_access_peer_id_fkey FOREIGN KEY (peer_id) REFERENCES public.federated_peers(id) ON DELETE SET NULL;


--
-- Name: federated_invocation_traces federated_invocation_traces_local_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_invocation_traces
    ADD CONSTRAINT federated_invocation_traces_local_agent_id_fkey FOREIGN KEY (local_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: federated_invocation_traces federated_invocation_traces_local_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_invocation_traces
    ADD CONSTRAINT federated_invocation_traces_local_conversation_id_fkey FOREIGN KEY (local_conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: federated_invocation_traces federated_invocation_traces_local_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_invocation_traces
    ADD CONSTRAINT federated_invocation_traces_local_ecosystem_id_fkey FOREIGN KEY (local_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: federation_abuse_reports federation_abuse_reports_peer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT federation_abuse_reports_peer_id_fkey FOREIGN KEY (peer_id) REFERENCES public.federated_peers(id) ON DELETE SET NULL;


--
-- Name: federation_abuse_reports federation_abuse_reports_reported_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT federation_abuse_reports_reported_by_agent_id_fkey FOREIGN KEY (reported_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: federation_abuse_reports federation_abuse_reports_reported_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT federation_abuse_reports_reported_by_user_id_fkey FOREIGN KEY (reported_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: federation_abuse_reports federation_abuse_reports_resolved_by_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT federation_abuse_reports_resolved_by_id_fkey FOREIGN KEY (resolved_by_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: federation_config federation_config_kill_switch_by_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_config
    ADD CONSTRAINT federation_config_kill_switch_by_id_fkey FOREIGN KEY (kill_switch_by_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: file_processing_jobs file_processing_jobs_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_processing_jobs
    ADD CONSTRAINT file_processing_jobs_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.files(id);


--
-- Name: file_storage_providers file_storage_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_storage_providers
    ADD CONSTRAINT file_storage_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: file_versions file_versions_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_versions
    ADD CONSTRAINT file_versions_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.files(id);


--
-- Name: files files_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files
    ADD CONSTRAINT files_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: files files_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files
    ADD CONSTRAINT files_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: files files_storage_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files
    ADD CONSTRAINT files_storage_provider_id_fkey FOREIGN KEY (storage_provider_id) REFERENCES public.file_storage_providers(id);


--
-- Name: files files_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.files
    ADD CONSTRAINT files_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: federation_abuse_reports fk_abuse_content_access; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federation_abuse_reports
    ADD CONSTRAINT fk_abuse_content_access FOREIGN KEY (content_access_id) REFERENCES public.federated_content_access(id) ON DELETE SET NULL;


--
-- Name: calendar_providers fk_calendar_providers_oauth_user_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.calendar_providers
    ADD CONSTRAINT fk_calendar_providers_oauth_user_id FOREIGN KEY (oauth_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: content fk_content_created_by_agent_id_agents; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT fk_content_created_by_agent_id_agents FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: content fk_content_created_by_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content
    ADD CONSTRAINT fk_content_created_by_user_id_users FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: dashboard_snapshots fk_dashboard_snapshots_ecosystem_id_ecosystems; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dashboard_snapshots
    ADD CONSTRAINT fk_dashboard_snapshots_ecosystem_id_ecosystems FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_data_residency_configs fk_ecosystem_data_residency_configs_ecosystem_id_ecosystems; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_data_residency_configs
    ADD CONSTRAINT fk_ecosystem_data_residency_configs_ecosystem_id_ecosystems FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ecosystem_database_configs fk_ecosystem_database_configs_ecosystem_id_ecosystems; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ecosystem_database_configs
    ADD CONSTRAINT fk_ecosystem_database_configs_ecosystem_id_ecosystems FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: federated_peers fk_federated_peers_trust_changed_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.federated_peers
    ADD CONSTRAINT fk_federated_peers_trust_changed_by FOREIGN KEY (trust_changed_by_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: glossary_terms glossary_terms_added_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_added_by_agent_id_fkey FOREIGN KEY (added_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: glossary_terms glossary_terms_added_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_added_by_user_id_fkey FOREIGN KEY (added_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: glossary_terms glossary_terms_broader_term_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_broader_term_id_fkey FOREIGN KEY (broader_term_id) REFERENCES public.glossary_terms(id) ON DELETE SET NULL;


--
-- Name: glossary_terms glossary_terms_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: glossary_terms glossary_terms_related_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_related_entity_id_fkey FOREIGN KEY (related_entity_id) REFERENCES public.ontology_entities(id) ON DELETE SET NULL;


--
-- Name: glossary_terms glossary_terms_superseded_by_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.glossary_terms
    ADD CONSTRAINT glossary_terms_superseded_by_id_fkey FOREIGN KEY (superseded_by_id) REFERENCES public.glossary_terms(id) ON DELETE SET NULL;


--
-- Name: job_installs job_installs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_installs
    ADD CONSTRAINT job_installs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: job_installs job_installs_release_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_installs
    ADD CONSTRAINT job_installs_release_id_fkey FOREIGN KEY (release_id) REFERENCES public.job_releases(id);


--
-- Name: job_releases job_releases_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_releases
    ADD CONSTRAINT job_releases_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.job_templates(id);


--
-- Name: job_results job_results_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_results
    ADD CONSTRAINT job_results_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.tasks(task_id);


--
-- Name: job_templates job_templates_owner_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_templates
    ADD CONSTRAINT job_templates_owner_ecosystem_id_fkey FOREIGN KEY (owner_ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: langgraph_workflows langgraph_workflows_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.langgraph_workflows
    ADD CONSTRAINT langgraph_workflows_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: langgraph_workflows langgraph_workflows_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.langgraph_workflows
    ADD CONSTRAINT langgraph_workflows_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: llm_cost_records llm_cost_records_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records
    ADD CONSTRAINT llm_cost_records_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: llm_cost_records llm_cost_records_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records
    ADD CONSTRAINT llm_cost_records_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: llm_cost_records llm_cost_records_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_cost_records
    ADD CONSTRAINT llm_cost_records_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.messages(id) ON DELETE CASCADE;


--
-- Name: log_aggregations log_aggregations_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_aggregations
    ADD CONSTRAINT log_aggregations_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: log_entries log_entries_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries
    ADD CONSTRAINT log_entries_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: log_entries log_entries_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries
    ADD CONSTRAINT log_entries_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: log_entries log_entries_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries
    ADD CONSTRAINT log_entries_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: log_entries log_entries_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.log_entries
    ADD CONSTRAINT log_entries_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: mcp_discovered_prompts mcp_discovered_prompts_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_prompts
    ADD CONSTRAINT mcp_discovered_prompts_server_instance_id_fkey FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id) ON DELETE CASCADE;


--
-- Name: mcp_discovered_prompts mcp_discovered_prompts_server_instance_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_prompts
    ADD CONSTRAINT mcp_discovered_prompts_server_instance_id_fkey1 FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: mcp_discovered_resources mcp_discovered_resources_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_resources
    ADD CONSTRAINT mcp_discovered_resources_server_instance_id_fkey FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id) ON DELETE CASCADE;


--
-- Name: mcp_discovered_resources mcp_discovered_resources_server_instance_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_resources
    ADD CONSTRAINT mcp_discovered_resources_server_instance_id_fkey1 FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: mcp_discovered_tools mcp_discovered_tools_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_discovered_tools
    ADD CONSTRAINT mcp_discovered_tools_server_instance_id_fkey FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: mcp_oauth_states mcp_oauth_states_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: mcp_oauth_states mcp_oauth_states_ecosystem_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_ecosystem_id_fkey1 FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: mcp_oauth_states mcp_oauth_states_mcp_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_mcp_instance_id_fkey FOREIGN KEY (mcp_instance_id) REFERENCES public.mcp_server_instances(id) ON DELETE CASCADE;


--
-- Name: mcp_oauth_states mcp_oauth_states_mcp_instance_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_mcp_instance_id_fkey1 FOREIGN KEY (mcp_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: mcp_oauth_states mcp_oauth_states_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.mcp_oauth_providers(id) ON DELETE CASCADE;


--
-- Name: mcp_oauth_states mcp_oauth_states_provider_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_provider_id_fkey1 FOREIGN KEY (provider_id) REFERENCES public.mcp_oauth_providers(id);


--
-- Name: mcp_oauth_states mcp_oauth_states_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: mcp_oauth_states mcp_oauth_states_user_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_oauth_states
    ADD CONSTRAINT mcp_oauth_states_user_id_fkey1 FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: mcp_server_definitions mcp_server_definitions_oauth_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_definitions
    ADD CONSTRAINT mcp_server_definitions_oauth_provider_id_fkey FOREIGN KEY (oauth_provider_id) REFERENCES public.mcp_oauth_providers(id);


--
-- Name: mcp_server_instances mcp_server_instances_definition_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances
    ADD CONSTRAINT mcp_server_instances_definition_id_fkey FOREIGN KEY (definition_id) REFERENCES public.mcp_server_definitions(id);


--
-- Name: mcp_server_instances mcp_server_instances_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances
    ADD CONSTRAINT mcp_server_instances_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: mcp_server_instances mcp_server_instances_oauth_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_instances
    ADD CONSTRAINT mcp_server_instances_oauth_user_id_fkey FOREIGN KEY (oauth_user_id) REFERENCES public.users(id);


--
-- Name: mcp_server_registry mcp_server_registry_discovered_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_server_registry
    ADD CONSTRAINT mcp_server_registry_discovered_by_agent_id_fkey FOREIGN KEY (discovered_by_agent_id) REFERENCES public.agents(id);


--
-- Name: mcp_tool_call_logs mcp_tool_call_logs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs
    ADD CONSTRAINT mcp_tool_call_logs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: mcp_tool_call_logs mcp_tool_call_logs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs
    ADD CONSTRAINT mcp_tool_call_logs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: mcp_tool_call_logs mcp_tool_call_logs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs
    ADD CONSTRAINT mcp_tool_call_logs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: mcp_tool_call_logs mcp_tool_call_logs_mcp_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_tool_call_logs
    ADD CONSTRAINT mcp_tool_call_logs_mcp_instance_id_fkey FOREIGN KEY (mcp_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: memory memory_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory
    ADD CONSTRAINT memory_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: memory_extraction_tracking memory_extraction_tracking_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking
    ADD CONSTRAINT memory_extraction_tracking_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: memory_extraction_tracking memory_extraction_tracking_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking
    ADD CONSTRAINT memory_extraction_tracking_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: memory_extraction_tracking memory_extraction_tracking_last_extracted_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking
    ADD CONSTRAINT memory_extraction_tracking_last_extracted_message_id_fkey FOREIGN KEY (last_extracted_message_id) REFERENCES public.messages(id) ON DELETE SET NULL;


--
-- Name: memory_extraction_tracking memory_extraction_tracking_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_extraction_tracking
    ADD CONSTRAINT memory_extraction_tracking_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: memory_links memory_links_source_memory_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_links
    ADD CONSTRAINT memory_links_source_memory_id_fkey FOREIGN KEY (source_memory_id) REFERENCES public.agent_memories(memory_id) ON DELETE CASCADE;


--
-- Name: memory_links memory_links_target_memory_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.memory_links
    ADD CONSTRAINT memory_links_target_memory_id_fkey FOREIGN KEY (target_memory_id) REFERENCES public.agent_memories(memory_id) ON DELETE CASCADE;


--
-- Name: messages messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: messages messages_source_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_source_agent_id_fkey FOREIGN KEY (source_agent_id) REFERENCES public.agents(id);


--
-- Name: messages messages_target_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_target_agent_id_fkey FOREIGN KEY (target_agent_id) REFERENCES public.agents(id);


--
-- Name: notification_deliveries notification_deliveries_notification_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_deliveries
    ADD CONSTRAINT notification_deliveries_notification_id_fkey FOREIGN KEY (notification_id) REFERENCES public.notifications(id) ON DELETE CASCADE;


--
-- Name: notification_preferences notification_preferences_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: notification_preferences notification_preferences_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: notifications notifications_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: notifications notifications_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: notifications notifications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: oauth2_access_tokens oauth2_access_tokens_authorization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_access_tokens
    ADD CONSTRAINT oauth2_access_tokens_authorization_id_fkey FOREIGN KEY (authorization_id) REFERENCES public.oauth2_authorizations(id);


--
-- Name: oauth2_access_tokens oauth2_access_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_access_tokens
    ADD CONSTRAINT oauth2_access_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: oauth2_authorization_codes oauth2_authorization_codes_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorization_codes
    ADD CONSTRAINT oauth2_authorization_codes_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: oauth2_authorizations oauth2_authorizations_client_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorizations
    ADD CONSTRAINT oauth2_authorizations_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.oauth2_clients(client_id);


--
-- Name: oauth2_authorizations oauth2_authorizations_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_authorizations
    ADD CONSTRAINT oauth2_authorizations_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: oauth2_clients oauth2_clients_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_clients
    ADD CONSTRAINT oauth2_clients_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: oauth2_refresh_tokens oauth2_refresh_tokens_access_token_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_refresh_tokens
    ADD CONSTRAINT oauth2_refresh_tokens_access_token_id_fkey FOREIGN KEY (access_token_id) REFERENCES public.oauth2_access_tokens(id);


--
-- Name: oauth2_refresh_tokens oauth2_refresh_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth2_refresh_tokens
    ADD CONSTRAINT oauth2_refresh_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: oauth_provider_configs oauth_provider_configs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.oauth_provider_configs
    ADD CONSTRAINT oauth_provider_configs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: ontology_entities ontology_entities_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_entities
    ADD CONSTRAINT ontology_entities_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ontology_entities ontology_entities_extracted_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_entities
    ADD CONSTRAINT ontology_entities_extracted_by_agent_id_fkey FOREIGN KEY (extracted_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: ontology_entities ontology_entities_ontology_version_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_entities
    ADD CONSTRAINT ontology_entities_ontology_version_id_fkey FOREIGN KEY (ontology_version_id) REFERENCES public.ontology_versions(id) ON DELETE SET NULL;


--
-- Name: ontology_extraction_logs ontology_extraction_logs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_extraction_logs
    ADD CONSTRAINT ontology_extraction_logs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: ontology_extraction_logs ontology_extraction_logs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_extraction_logs
    ADD CONSTRAINT ontology_extraction_logs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ontology_relationships ontology_relationships_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships
    ADD CONSTRAINT ontology_relationships_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: ontology_relationships ontology_relationships_extracted_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships
    ADD CONSTRAINT ontology_relationships_extracted_by_agent_id_fkey FOREIGN KEY (extracted_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: ontology_relationships ontology_relationships_source_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships
    ADD CONSTRAINT ontology_relationships_source_entity_id_fkey FOREIGN KEY (source_entity_id) REFERENCES public.ontology_entities(id) ON DELETE CASCADE;


--
-- Name: ontology_relationships ontology_relationships_target_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_relationships
    ADD CONSTRAINT ontology_relationships_target_entity_id_fkey FOREIGN KEY (target_entity_id) REFERENCES public.ontology_entities(id) ON DELETE CASCADE;


--
-- Name: ontology_versions ontology_versions_created_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_versions
    ADD CONSTRAINT ontology_versions_created_by_agent_id_fkey FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: ontology_versions ontology_versions_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_versions
    ADD CONSTRAINT ontology_versions_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: ontology_versions ontology_versions_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ontology_versions
    ADD CONSTRAINT ontology_versions_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: peer_agent_cache peer_agent_cache_peer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.peer_agent_cache
    ADD CONSTRAINT peer_agent_cache_peer_id_fkey FOREIGN KEY (peer_id) REFERENCES public.federated_peers(id) ON DELETE CASCADE;


--
-- Name: pending_invites pending_invites_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pending_invites
    ADD CONSTRAINT pending_invites_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: phone_messages phone_messages_binding_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages
    ADD CONSTRAINT phone_messages_binding_id_fkey FOREIGN KEY (binding_id) REFERENCES public.phone_number_bindings(id);


--
-- Name: phone_messages phone_messages_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages
    ADD CONSTRAINT phone_messages_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: phone_messages phone_messages_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_messages
    ADD CONSTRAINT phone_messages_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.phone_providers(id);


--
-- Name: phone_number_bindings phone_number_bindings_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings
    ADD CONSTRAINT phone_number_bindings_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: phone_number_bindings phone_number_bindings_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings
    ADD CONSTRAINT phone_number_bindings_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: phone_number_bindings phone_number_bindings_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_number_bindings
    ADD CONSTRAINT phone_number_bindings_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.phone_providers(id);


--
-- Name: phone_providers phone_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_providers
    ADD CONSTRAINT phone_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: phone_sessions phone_sessions_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: phone_sessions phone_sessions_binding_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_binding_id_fkey FOREIGN KEY (binding_id) REFERENCES public.phone_number_bindings(id);


--
-- Name: phone_sessions phone_sessions_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: phone_sessions phone_sessions_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: phone_sessions phone_sessions_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.phone_sessions
    ADD CONSTRAINT phone_sessions_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.phone_providers(id);


--
-- Name: project_providers project_providers_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: project_providers project_providers_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: project_providers project_providers_ecosystem_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_ecosystem_id_fkey1 FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: project_providers project_providers_oauth_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_oauth_user_id_fkey FOREIGN KEY (oauth_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: project_providers project_providers_oauth_user_id_fkey1; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_providers
    ADD CONSTRAINT project_providers_oauth_user_id_fkey1 FOREIGN KEY (oauth_user_id) REFERENCES public.users(id);


--
-- Name: prompt_graph_executions prompt_graph_executions_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: prompt_graph_executions prompt_graph_executions_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: prompt_graph_executions prompt_graph_executions_graph_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_graph_id_fkey FOREIGN KEY (graph_id) REFERENCES public.prompt_graphs(id);


--
-- Name: prompt_graph_executions prompt_graph_executions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graph_executions
    ADD CONSTRAINT prompt_graph_executions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: prompt_graphs prompt_graphs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graphs
    ADD CONSTRAINT prompt_graphs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: prompt_graphs prompt_graphs_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graphs
    ADD CONSTRAINT prompt_graphs_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: prompt_graphs prompt_graphs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.prompt_graphs
    ADD CONSTRAINT prompt_graphs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: provider_model_capability_history provider_model_capability_history_model_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_capability_history
    ADD CONSTRAINT provider_model_capability_history_model_id_fkey FOREIGN KEY (model_id) REFERENCES public.provider_models(id) ON DELETE CASCADE;


--
-- Name: provider_model_snapshots provider_model_snapshots_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_model_snapshots
    ADD CONSTRAINT provider_model_snapshots_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: public_interactions public_interactions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.public_interactions
    ADD CONSTRAINT public_interactions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: resource_trigger_rules resource_trigger_rules_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.resource_trigger_rules
    ADD CONSTRAINT resource_trigger_rules_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: review_activities review_activities_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_activities
    ADD CONSTRAINT review_activities_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: review_activities review_activities_review_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_activities
    ADD CONSTRAINT review_activities_review_id_fkey FOREIGN KEY (review_id) REFERENCES public.agent_response_reviews(id);


--
-- Name: review_activities review_activities_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_activities
    ADD CONSTRAINT review_activities_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: review_assignments review_assignments_assigned_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments
    ADD CONSTRAINT review_assignments_assigned_by_user_id_fkey FOREIGN KEY (assigned_by_user_id) REFERENCES public.users(id);


--
-- Name: review_assignments review_assignments_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments
    ADD CONSTRAINT review_assignments_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: review_assignments review_assignments_review_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments
    ADD CONSTRAINT review_assignments_review_id_fkey FOREIGN KEY (review_id) REFERENCES public.agent_response_reviews(id);


--
-- Name: review_assignments review_assignments_reviewer_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_assignments
    ADD CONSTRAINT review_assignments_reviewer_user_id_fkey FOREIGN KEY (reviewer_user_id) REFERENCES public.users(id);


--
-- Name: rlhf_signals rlhf_signals_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.rlhf_signals
    ADD CONSTRAINT rlhf_signals_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: search_costs search_costs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs
    ADD CONSTRAINT search_costs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: search_costs search_costs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs
    ADD CONSTRAINT search_costs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: search_costs search_costs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs
    ADD CONSTRAINT search_costs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: search_costs search_costs_mcp_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_costs
    ADD CONSTRAINT search_costs_mcp_server_instance_id_fkey FOREIGN KEY (mcp_server_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: seo_metadata seo_metadata_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata
    ADD CONSTRAINT seo_metadata_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: seo_metadata seo_metadata_last_generated_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata
    ADD CONSTRAINT seo_metadata_last_generated_by_agent_id_fkey FOREIGN KEY (last_generated_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: seo_metadata seo_metadata_source_summary_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.seo_metadata
    ADD CONSTRAINT seo_metadata_source_summary_id_fkey FOREIGN KEY (source_summary_id) REFERENCES public.summaries(id) ON DELETE SET NULL;


--
-- Name: sitewide_notices sitewide_notices_created_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sitewide_notices
    ADD CONSTRAINT sitewide_notices_created_by_agent_id_fkey FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: sitewide_notices sitewide_notices_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sitewide_notices
    ADD CONSTRAINT sitewide_notices_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: sitewide_notices sitewide_notices_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sitewide_notices
    ADD CONSTRAINT sitewide_notices_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: social_activities social_activities_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_activities
    ADD CONSTRAINT social_activities_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: social_activities social_activities_initiator_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_activities
    ADD CONSTRAINT social_activities_initiator_agent_id_fkey FOREIGN KEY (initiator_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: social_posts social_posts_author_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_author_agent_id_fkey FOREIGN KEY (author_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: social_posts social_posts_author_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_author_user_id_fkey FOREIGN KEY (author_user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: social_posts social_posts_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: social_posts social_posts_parent_post_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_parent_post_id_fkey FOREIGN KEY (parent_post_id) REFERENCES public.social_posts(id) ON DELETE CASCADE;


--
-- Name: social_posts social_posts_related_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_posts
    ADD CONSTRAINT social_posts_related_ecosystem_id_fkey FOREIGN KEY (related_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: social_reactions social_reactions_post_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions
    ADD CONSTRAINT social_reactions_post_id_fkey FOREIGN KEY (post_id) REFERENCES public.social_posts(id) ON DELETE CASCADE;


--
-- Name: social_reactions social_reactions_reactor_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions
    ADD CONSTRAINT social_reactions_reactor_agent_id_fkey FOREIGN KEY (reactor_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: social_reactions social_reactions_reactor_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions
    ADD CONSTRAINT social_reactions_reactor_ecosystem_id_fkey FOREIGN KEY (reactor_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: social_reactions social_reactions_reactor_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_reactions
    ADD CONSTRAINT social_reactions_reactor_user_id_fkey FOREIGN KEY (reactor_user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: social_rooms social_rooms_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_rooms
    ADD CONSTRAINT social_rooms_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: social_rooms social_rooms_owner_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_rooms
    ADD CONSTRAINT social_rooms_owner_ecosystem_id_fkey FOREIGN KEY (owner_ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE SET NULL;


--
-- Name: summaries summaries_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries
    ADD CONSTRAINT summaries_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: summaries summaries_generated_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries
    ADD CONSTRAINT summaries_generated_by_agent_id_fkey FOREIGN KEY (generated_by_agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: summaries summaries_generated_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summaries
    ADD CONSTRAINT summaries_generated_by_user_id_fkey FOREIGN KEY (generated_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: system_integrity_reports system_integrity_reports_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_integrity_reports
    ADD CONSTRAINT system_integrity_reports_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: system_prompt_templates system_prompt_templates_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.system_prompt_templates
    ADD CONSTRAINT system_prompt_templates_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: task_approvals task_approvals_approval_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals
    ADD CONSTRAINT task_approvals_approval_agent_id_fkey FOREIGN KEY (approval_agent_id) REFERENCES public.agents(id);


--
-- Name: task_approvals task_approvals_approved_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals
    ADD CONSTRAINT task_approvals_approved_by_user_id_fkey FOREIGN KEY (approved_by_user_id) REFERENCES public.users(id);


--
-- Name: task_approvals task_approvals_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals
    ADD CONSTRAINT task_approvals_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: task_approvals task_approvals_ethical_review_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.task_approvals
    ADD CONSTRAINT task_approvals_ethical_review_agent_id_fkey FOREIGN KEY (ethical_review_agent_id) REFERENCES public.agents(id);


--
-- Name: tasks tasks_created_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_created_by_agent_id_fkey FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id);


--
-- Name: tasks tasks_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: tasks tasks_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: tasks tasks_parent_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_parent_task_id_fkey FOREIGN KEY (parent_task_id) REFERENCES public.tasks(id);


--
-- Name: tasks tasks_source_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_source_conversation_id_fkey FOREIGN KEY (source_conversation_id) REFERENCES public.conversations(id);


--
-- Name: tasks tasks_target_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_target_agent_id_fkey FOREIGN KEY (target_agent_id) REFERENCES public.agents(id);


--
-- Name: test_executions test_executions_batch_execution_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_executions
    ADD CONSTRAINT test_executions_batch_execution_id_fkey FOREIGN KEY (batch_execution_id) REFERENCES public.batch_executions(id);


--
-- Name: test_executions test_executions_test_suite_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_executions
    ADD CONSTRAINT test_executions_test_suite_id_fkey FOREIGN KEY (test_suite_id) REFERENCES public.test_suites(id);


--
-- Name: test_prompts test_prompts_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: test_prompts test_prompts_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: test_prompts test_prompts_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: test_prompts test_prompts_test_suite_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_prompts
    ADD CONSTRAINT test_prompts_test_suite_id_fkey FOREIGN KEY (test_suite_id) REFERENCES public.test_suites(id);


--
-- Name: test_suites test_suites_created_by_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites
    ADD CONSTRAINT test_suites_created_by_agent_id_fkey FOREIGN KEY (created_by_agent_id) REFERENCES public.agents(id);


--
-- Name: test_suites test_suites_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites
    ADD CONSTRAINT test_suites_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: test_suites test_suites_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_suites
    ADD CONSTRAINT test_suites_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: test_variables test_variables_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_variables
    ADD CONSTRAINT test_variables_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);


--
-- Name: test_variables test_variables_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_variables
    ADD CONSTRAINT test_variables_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: test_variables test_variables_test_suite_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.test_variables
    ADD CONSTRAINT test_variables_test_suite_id_fkey FOREIGN KEY (test_suite_id) REFERENCES public.test_suites(id);


--
-- Name: tool_profiles tool_profiles_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_profiles
    ADD CONSTRAINT tool_profiles_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: tool_profiles tool_profiles_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_profiles
    ADD CONSTRAINT tool_profiles_server_instance_id_fkey FOREIGN KEY (server_instance_id) REFERENCES public.mcp_server_instances(id) ON DELETE CASCADE;


--
-- Name: user_ecosystem_memberships user_ecosystem_memberships_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_ecosystem_memberships
    ADD CONSTRAINT user_ecosystem_memberships_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: user_ecosystem_memberships user_ecosystem_memberships_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_ecosystem_memberships
    ADD CONSTRAINT user_ecosystem_memberships_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: user_notice_dismissals user_notice_dismissals_notice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notice_dismissals
    ADD CONSTRAINT user_notice_dismissals_notice_id_fkey FOREIGN KEY (notice_id) REFERENCES public.sitewide_notices(id) ON DELETE CASCADE;


--
-- Name: user_notice_dismissals user_notice_dismissals_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notice_dismissals
    ADD CONSTRAINT user_notice_dismissals_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: user_sessions user_sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: vector_audit_logs vector_audit_logs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_audit_logs
    ADD CONSTRAINT vector_audit_logs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: vector_audit_logs vector_audit_logs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_audit_logs
    ADD CONSTRAINT vector_audit_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: vector_db_analytics vector_db_analytics_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_db_analytics
    ADD CONSTRAINT vector_db_analytics_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: vector_db_analytics vector_db_analytics_collection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_db_analytics
    ADD CONSTRAINT vector_db_analytics_collection_id_fkey FOREIGN KEY (collection_id) REFERENCES public.ecosystem_vector_collections(id);


--
-- Name: vector_db_analytics vector_db_analytics_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vector_db_analytics
    ADD CONSTRAINT vector_db_analytics_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: video_generation_costs video_generation_costs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs
    ADD CONSTRAINT video_generation_costs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id);


--
-- Name: video_generation_costs video_generation_costs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs
    ADD CONSTRAINT video_generation_costs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);


--
-- Name: video_generation_costs video_generation_costs_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs
    ADD CONSTRAINT video_generation_costs_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id);


--
-- Name: video_generation_costs video_generation_costs_mcp_server_instance_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.video_generation_costs
    ADD CONSTRAINT video_generation_costs_mcp_server_instance_id_fkey FOREIGN KEY (mcp_server_instance_id) REFERENCES public.mcp_server_instances(id);


--
-- Name: visualizer_presets visualizer_presets_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.visualizer_presets
    ADD CONSTRAINT visualizer_presets_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: visualizer_presets visualizer_presets_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.visualizer_presets
    ADD CONSTRAINT visualizer_presets_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: workflow_executions workflow_executions_ecosystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions
    ADD CONSTRAINT workflow_executions_ecosystem_id_fkey FOREIGN KEY (ecosystem_id) REFERENCES public.ecosystems(id) ON DELETE CASCADE;


--
-- Name: workflow_executions workflow_executions_task_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions
    ADD CONSTRAINT workflow_executions_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.tasks(id);


--
-- Name: workflow_executions workflow_executions_triggered_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions
    ADD CONSTRAINT workflow_executions_triggered_by_user_id_fkey FOREIGN KEY (triggered_by_user_id) REFERENCES public.users(id);


--
-- Name: workflow_executions workflow_executions_workflow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_executions
    ADD CONSTRAINT workflow_executions_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES public.langgraph_workflows(id) ON DELETE CASCADE;


--
-- Name: workflow_node_executions workflow_node_executions_execution_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_node_executions
    ADD CONSTRAINT workflow_node_executions_execution_id_fkey FOREIGN KEY (execution_id) REFERENCES public.workflow_executions(id) ON DELETE CASCADE;


--
-- Name: workflow_versions workflow_versions_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_versions
    ADD CONSTRAINT workflow_versions_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: workflow_versions workflow_versions_workflow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_versions
    ADD CONSTRAINT workflow_versions_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES public.langgraph_workflows(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

\unrestrict QIqZp7ev10Yzs0WI0twj9DfohMu3yEdhfwD4CiuDEiSnNAuC58QnbZ9ufSjatpz

