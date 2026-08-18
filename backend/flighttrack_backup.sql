--
-- PostgreSQL database dump
--

\restrict bX03cmzZ9i9CVFJuMvS7sKsqpFebcUjyfUniGpnTl8BxU2bgSz6BencPLxU0ryf

-- Dumped from database version 16.14 (Debian 16.14-1.pgdg13+1)
-- Dumped by pg_dump version 16.14 (Debian 16.14-1.pgdg13+1)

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

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: conversations; Type: TABLE; Schema: public; Owner: flighttrack_user
--

CREATE TABLE public.conversations (
    id integer NOT NULL,
    user_id integer NOT NULL,
    title character varying(255),
    summary text,
    summary_message_id integer,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


ALTER TABLE public.conversations OWNER TO flighttrack_user;

--
-- Name: conversations_id_seq; Type: SEQUENCE; Schema: public; Owner: flighttrack_user
--

CREATE SEQUENCE public.conversations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.conversations_id_seq OWNER TO flighttrack_user;

--
-- Name: conversations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: flighttrack_user
--

ALTER SEQUENCE public.conversations_id_seq OWNED BY public.conversations.id;


--
-- Name: flights; Type: TABLE; Schema: public; Owner: flighttrack_user
--

CREATE TABLE public.flights (
    id bigint NOT NULL,
    created_at timestamp with time zone,
    updated_at timestamp with time zone,
    deleted_at timestamp with time zone,
    flight_number character varying(20) NOT NULL,
    airline character varying(100),
    departure character varying(100),
    destination character varying(100),
    status character varying(50),
    departure_time text,
    arrival_time text
);


ALTER TABLE public.flights OWNER TO flighttrack_user;

--
-- Name: flights_id_seq; Type: SEQUENCE; Schema: public; Owner: flighttrack_user
--

CREATE SEQUENCE public.flights_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.flights_id_seq OWNER TO flighttrack_user;

--
-- Name: flights_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: flighttrack_user
--

ALTER SEQUENCE public.flights_id_seq OWNED BY public.flights.id;


--
-- Name: messages; Type: TABLE; Schema: public; Owner: flighttrack_user
--

CREATE TABLE public.messages (
    id integer NOT NULL,
    conversation_id integer NOT NULL,
    role character varying(20) NOT NULL,
    content text NOT NULL,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.messages OWNER TO flighttrack_user;

--
-- Name: messages_id_seq; Type: SEQUENCE; Schema: public; Owner: flighttrack_user
--

CREATE SEQUENCE public.messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.messages_id_seq OWNER TO flighttrack_user;

--
-- Name: messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: flighttrack_user
--

ALTER SEQUENCE public.messages_id_seq OWNED BY public.messages.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: flighttrack_user
--

CREATE TABLE public.users (
    id integer NOT NULL,
    email character varying(255) NOT NULL,
    username character varying(100) NOT NULL,
    password_hash character varying(255) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.users OWNER TO flighttrack_user;

--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: flighttrack_user
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.users_id_seq OWNER TO flighttrack_user;

--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: flighttrack_user
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: conversations id; Type: DEFAULT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.conversations ALTER COLUMN id SET DEFAULT nextval('public.conversations_id_seq'::regclass);


--
-- Name: flights id; Type: DEFAULT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.flights ALTER COLUMN id SET DEFAULT nextval('public.flights_id_seq'::regclass);


--
-- Name: messages id; Type: DEFAULT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.messages ALTER COLUMN id SET DEFAULT nextval('public.messages_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Data for Name: conversations; Type: TABLE DATA; Schema: public; Owner: flighttrack_user
--

COPY public.conversations (id, user_id, title, summary, summary_message_id, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: flights; Type: TABLE DATA; Schema: public; Owner: flighttrack_user
--

COPY public.flights (id, created_at, updated_at, deleted_at, flight_number, airline, departure, destination, status, departure_time, arrival_time) FROM stdin;
\.


--
-- Data for Name: messages; Type: TABLE DATA; Schema: public; Owner: flighttrack_user
--

COPY public.messages (id, conversation_id, role, content, created_at) FROM stdin;
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: flighttrack_user
--

COPY public.users (id, email, username, password_hash, created_at) FROM stdin;
1	john@test.com	john	$2b$12$vzsHuVEWnDe2wc7tf.G5K.AL5iwIzCXwGqWx68UxFLv/mfd7O3F2u	2026-08-07 14:50:22.713836+00
\.


--
-- Name: conversations_id_seq; Type: SEQUENCE SET; Schema: public; Owner: flighttrack_user
--

SELECT pg_catalog.setval('public.conversations_id_seq', 1, false);


--
-- Name: flights_id_seq; Type: SEQUENCE SET; Schema: public; Owner: flighttrack_user
--

SELECT pg_catalog.setval('public.flights_id_seq', 1, false);


--
-- Name: messages_id_seq; Type: SEQUENCE SET; Schema: public; Owner: flighttrack_user
--

SELECT pg_catalog.setval('public.messages_id_seq', 1, false);


--
-- Name: users_id_seq; Type: SEQUENCE SET; Schema: public; Owner: flighttrack_user
--

SELECT pg_catalog.setval('public.users_id_seq', 1, true);


--
-- Name: conversations conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_pkey PRIMARY KEY (id);


--
-- Name: flights flights_pkey; Type: CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.flights
    ADD CONSTRAINT flights_pkey PRIMARY KEY (id);


--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: idx_flights_deleted_at; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX idx_flights_deleted_at ON public.flights USING btree (deleted_at);


--
-- Name: ix_conversations_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_conversations_id ON public.conversations USING btree (id);


--
-- Name: ix_conversations_summary_message_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_conversations_summary_message_id ON public.conversations USING btree (summary_message_id);


--
-- Name: ix_conversations_user_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_conversations_user_id ON public.conversations USING btree (user_id);


--
-- Name: ix_messages_conversation_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_messages_conversation_id ON public.messages USING btree (conversation_id);


--
-- Name: ix_messages_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_messages_id ON public.messages USING btree (id);


--
-- Name: ix_users_email; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);


--
-- Name: ix_users_id; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE INDEX ix_users_id ON public.users USING btree (id);


--
-- Name: ix_users_username; Type: INDEX; Schema: public; Owner: flighttrack_user
--

CREATE UNIQUE INDEX ix_users_username ON public.users USING btree (username);


--
-- Name: conversations conversations_summary_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_summary_message_id_fkey FOREIGN KEY (summary_message_id) REFERENCES public.messages(id) ON DELETE SET NULL;


--
-- Name: conversations conversations_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: messages messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: flighttrack_user
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

\unrestrict bX03cmzZ9i9CVFJuMvS7sKsqpFebcUjyfUniGpnTl8BxU2bgSz6BencPLxU0ryf

