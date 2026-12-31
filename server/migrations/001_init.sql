-- Schéma initial de Rod Lésans.

create extension if not exists postgis;

create table stations (
    id          bigint primary key,
    geom        geography(Point, 4326) not null,
    address     text not null default '',
    postcode    text not null default '',
    city        text not null default '',
    hours       jsonb,
    updated_at  timestamptz not null default now()
);
create index stations_geom_idx on stations using gist (geom);

create table prices (
    station_id   bigint not null references stations (id) on delete cascade,
    fuel         text not null,
    price        numeric(5, 3) not null,
    updated_at   timestamptz not null,
    out_of_stock boolean not null default false,
    primary key (station_id, fuel)
);
create index prices_fuel_idx on prices (fuel) where not out_of_stock;

-- Une ligne à chaque changement de prix ou de date : l'historique des prix.
create table price_history (
    station_id bigint not null,
    fuel       text not null,
    price      numeric(5, 3) not null,
    updated_at timestamptz not null,
    primary key (station_id, fuel, updated_at)
);

-- Un compte rendu par import du flux officiel.
create table ingest_runs (
    id          bigint generated always as identity primary key,
    finished_at timestamptz not null default now(),
    received    integer not null,
    stored      integer not null,
    skipped     integer not null
);
