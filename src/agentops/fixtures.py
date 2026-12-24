"""Deterministic synthetic rows. Same seed, same rows, same checksum."""
from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Iterator
from datetime import date, datetime, timedelta

from .catalog import TABLES

SEED = 20240115
BOROS = ["Manhattan", "Bronx", "Brooklyn", "Queens", "Staten Island"]
CODE = {"Manhattan": "M", "Bronx": "X", "Brooklyn": "K", "Queens": "Q", "Staten Island": "R"}
ZIPS = {
    "Manhattan": ["10001", "10003", "10009", "10025", "10027", "10036"],
    "Bronx": ["10451", "10456", "10458", "10463", "10467"],
    "Brooklyn": ["11201", "11206", "11211", "11215", "11226", "11235"],
    "Queens": ["11101", "11354", "11372", "11375", "11432"],
    "Staten Island": ["10301", "10304", "10312", "10314"],
}
HOODS = {
    "Manhattan": ["Chelsea", "East Village", "Harlem", "Midtown", "Upper West Side"],
    "Bronx": ["Fordham", "Mott Haven", "Riverdale", "Norwood"],
    "Brooklyn": ["Williamsburg", "Park Slope", "Flatbush", "Bushwick", "Brighton Beach"],
    "Queens": ["Astoria", "Flushing", "Jackson Heights", "Forest Hills", "Jamaica"],
    "Staten Island": ["St. George", "Stapleton", "Great Kills", "New Springville"],
}
START, END = date(2022, 1, 1), date(2024, 12, 31)


def _pick(r: random.Random, weighted: dict):
    return r.choices(list(weighted), weights=list(weighted.values()))[0]


def _day(r: random.Random, start=START, end=END) -> date:
    return start + timedelta(days=r.randrange((end - start).days + 1))


def _at(r: random.Random, d: date) -> datetime:
    return datetime(d.year, d.month, d.day, r.randrange(24), r.randrange(60))


def _place(r, weights=(25, 19, 31, 20, 5)):
    b = r.choices(BOROS, weights=weights)[0]
    return b, r.choice(ZIPS[b])


def service_requests_311(r):
    topics = {
        ("Noise - Residential", "NYPD"): (24, ["Loud Music/Party", "Banging/Pounding", "Loud Talking"]),
        ("Illegal Parking", "NYPD"): (18, ["Blocked Hydrant", "Double Parked", "Commercial Overnight Parking"]),
        ("HEAT/HOT WATER", "HPD"): (16, ["ENTIRE BUILDING", "APARTMENT ONLY"]),
        ("Blocked Driveway", "NYPD"): (10, ["No Access", "Partial Access"]),
        ("Street Condition", "DOT"): (9, ["Pothole", "Cave-in", "Rough Surface"]),
        ("Rodent", "DOHMH"): (7, ["Rat Sighting", "Mouse Sighting", "Signs of Rodents"]),
        ("Water System", "DEP"): (6, ["Hydrant Running", "Leak", "No Water"]),
        ("Dirty Condition", "DSNY"): (6, ["Trash", "Litter"]),
        ("Graffiti", "DSNY"): (3, ["Graffiti"]),
        ("Damaged Tree", "DPR"): (4, ["Branch Cracked", "Tree Uprooted"]),
    }
    for i in range(6000):
        b, z = _place(r)
        (topic, agency) = _pick(r, {k: v[0] for k, v in topics.items()})
        made = _at(r, _day(r))
        status = _pick(r, {"Closed": 84, "Open": 9, "In Progress": 7})
        closed = made + timedelta(hours=r.expovariate(1 / 60)) if status == "Closed" else None
        yield (60000000 + i, made, closed and closed.replace(microsecond=0), agency, topic,
               r.choice(topics[(topic, agency)][1]), z, b.upper(), status,
               _pick(r, {"PHONE": 40, "ONLINE": 34, "MOBILE": 26}))


def restaurant_inspections(r):
    cuisines = {"American": 22, "Chinese": 14, "Coffee/Tea": 10, "Pizza": 9, "Italian": 8, "Mexican": 8,
                "Japanese": 6, "Caribbean": 6, "Indian": 5, "Korean": 4, "Thai": 4, "Mediterranean": 4}
    a = ["Golden", "Little", "Corner", "Blue", "Lucky", "Grand", "Village", "Royal", "Sunny", "Uptown"]
    k = ["Spoon", "Table", "Kitchen", "Garden", "Lantern", "Oven", "Harbor", "Fork", "Cup", "Hearth"]
    n = 0
    for i in range(900):
        b, z = _place(r, (38, 10, 26, 22, 4))
        cuisine = _pick(r, cuisines)
        name = f"{r.choice(a)} {r.choice(k)} {i + 1}".upper()
        for _ in range(r.randint(1, 5)):
            score = min(90, int(r.gammavariate(2.2, 7)))
            grade = "A" if score <= 13 else "B" if score <= 27 else "C"
            if r.random() < 0.12:
                grade = None
            cited = score > 0
            yield (n + 1, 40000000 + i, name, b, z, cuisine, _day(r),
                   r.choice(["04L", "08A", "10F", "06D", "02G", "04N"]) if cited else None,
                   ("Critical" if r.random() < 0.55 else "Not Critical") if cited else None, score, grade)
            n += 1


def motor_vehicle_collisions(r):
    factors = {"Driver Inattention/Distraction": 30, "Following Too Closely": 14, "Failure to Yield Right-of-Way": 13,
               "Unsafe Speed": 9, "Backing Unsafely": 8, "Alcohol Involvement": 4, "Passing Too Closely": 7,
               "Unspecified": 15}
    kinds = {"Sedan": 45, "Station Wagon/Sport Utility Vehicle": 32, "Taxi": 7, "Bus": 4, "Box Truck": 5,
             "Bike": 4, "Motorcycle": 3}
    for i in range(4000):
        b, z = _place(r, (17, 17, 34, 28, 4))
        known = r.random() > 0.12
        ped = int(r.random() < 0.07)
        cyc = int(r.random() < 0.05)
        inj = ped + cyc + _pick(r, {0: 66, 1: 23, 2: 7, 3: 3, 4: 1})
        yield (4500000 + i, _day(r), _pick(r, {h: 3 + (6 if 7 <= h <= 19 else 0) + (3 if 16 <= h <= 18 else 0)
                                              for h in range(24)}),
               b.upper() if known else None, z if known else None, inj, int(r.random() < 0.006), ped, cyc,
               _pick(r, factors), _pick(r, kinds))


def nypd_complaints(r):
    crimes = {("PETIT LARCENY", "MISDEMEANOR"): 24, ("HARRASSMENT 2", "VIOLATION"): 18,
              ("ASSAULT 3 & RELATED OFFENSES", "MISDEMEANOR"): 13, ("GRAND LARCENY", "FELONY"): 13,
              ("CRIMINAL MISCHIEF", "MISDEMEANOR"): 10, ("FELONY ASSAULT", "FELONY"): 7, ("ROBBERY", "FELONY"): 5,
              ("BURGLARY", "FELONY"): 4, ("GRAND LARCENY OF MOTOR VEHICLE", "FELONY"): 4,
              ("DANGEROUS DRUGS", "MISDEMEANOR"): 2}
    prem = {"STREET": 33, "RESIDENCE - APT. HOUSE": 25, "CHAIN STORE": 12, "RESIDENCE-HOUSE": 10,
            "TRANSIT - NYC SUBWAY": 8, "RESTAURANT/DINER": 5, "PARK/PLAYGROUND": 4, "GROCERY/BODEGA": 3}
    pct = {"Manhattan": [1, 9, 14, 24, 28], "Bronx": [40, 44, 46, 52], "Brooklyn": [60, 70, 75, 84, 90],
           "Queens": [103, 109, 112, 114], "Staten Island": [120, 121, 122]}
    for i in range(4000):
        b, _ = _place(r, (26, 23, 28, 19, 4))
        crime, level = _pick(r, crimes)
        yield (280000000 + i, _day(r), b.upper(), r.choice(pct[b]), crime, level,
               _pick(r, {"COMPLETED": 97, "ATTEMPTED": 3} if level != "FELONY" else {"COMPLETED": 92, "ATTEMPTED": 8}),
               _pick(r, prem))


def dob_permits(r):
    for i in range(2500):
        b, z = _place(r, (34, 13, 28, 20, 5))
        job = _pick(r, {"A2": 55, "A1": 10, "A3": 18, "NB": 12, "DM": 5})
        scale = {"NB": 2.4e6, "A1": 5e5, "A2": 9e4, "A3": 2e4, "DM": 6e4}[job]
        issued = _day(r)
        yield (3000000 + i, b.upper(), z, job,
               _pick(r, {"ISSUED": 78, "RE-ISSUED": 15, "IN PROCESS": 5, "REVOKED": 2}), issued,
               issued + timedelta(days=r.choice([90, 180, 365])),
               _pick(r, {"CORPORATION": 45, "INDIVIDUAL": 28, "PARTNERSHIP": 15, "CONDO/CO-OP": 9, "NYC AGENCY": 3}),
               round(r.lognormvariate(0, 0.8) * scale, 2))


def hpd_violations(r):
    for i in range(4000):
        b, z = _place(r, (22, 31, 34, 11, 2))
        yield (15000000 + i, 100000 + r.randrange(1400), b.upper(), z, _pick(r, {"A": 24, "B": 50, "C": 26}),
               _day(r), _pick(r, {"PAINT/PLASTER": 21, "PESTS": 19, "PLUMBING": 17, "HEAT AND HOT WATER": 14,
                                  "LEAD-BASED PAINT": 10, "SMOKE DETECTOR": 10, "MOLD": 9}),
               _pick(r, {"Close": 68, "Open": 32}), _pick(r, {"N": 92, "Y": 8}))


def street_trees(r):
    species = {"London planetree": 18, "honeylocust": 14, "Callery pear": 13, "pin oak": 11, "Norway maple": 9,
               "littleleaf linden": 7, "cherry": 7, "ginkgo": 6, "red maple": 6, "Japanese zelkova": 6,
               "American elm": 3}
    for i in range(5000):
        b, z = _place(r, (10, 13, 27, 36, 14))
        status = _pick(r, {"Alive": 95, "Dead": 2, "Stump": 3})
        yield (180000 + i, _day(r, date(2023, 5, 1), date(2024, 10, 31)), max(1, int(r.gammavariate(2.4, 4.8))),
               status, _pick(r, {"Good": 81, "Fair": 15, "Poor": 4}) if status == "Alive" else None,
               _pick(r, species) if status == "Alive" else None, _pick(r, {"NoDamage": 71, "Damage": 29}),
               b, z, r.choice(HOODS[b]))


def property_sales(r):
    kinds = {"ONE FAMILY DWELLINGS": 26, "TWO FAMILY DWELLINGS": 20, "CONDOS - ELEVATOR APARTMENTS": 20,
             "COOPS - ELEVATOR APARTMENTS": 20, "RENTALS - WALKUP APARTMENTS": 8, "OFFICE BUILDINGS": 2,
             "STORE BUILDINGS": 4}
    level = {"Manhattan": 1.5e6, "Bronx": 5.2e5, "Brooklyn": 9.5e5, "Queens": 7.2e5, "Staten Island": 6e5}
    for i in range(2500):
        b, z = _place(r, (24, 12, 27, 28, 9))
        kind = _pick(r, kinds)
        units = {"ONE FAMILY DWELLINGS": 1, "TWO FAMILY DWELLINGS": 2, "RENTALS - WALKUP APARTMENTS": r.randint(4, 24),
                 "OFFICE BUILDINGS": 0, "STORE BUILDINGS": 0}.get(kind, 1)
        big = {"OFFICE BUILDINGS": 6, "RENTALS - WALKUP APARTMENTS": 3}.get(kind, 1)
        price = 0 if r.random() < 0.14 else round(level[b] * big * r.lognormvariate(0, 0.5), -3)
        yield (i + 1, BOROS.index(b) + 1, r.choice(HOODS[b]), kind, z, units,
               int(1300 * big * r.lognormvariate(0, 0.3)),
               r.randint(1899, 2021), price, _day(r))


def high_schools(r):
    areas = {"Humanities & Interdisciplinary": 24, "Science & Math": 18, "Performing Arts": 10, "Business": 9,
             "Computer Science & Technology": 12, "Law & Government": 8, "Health Professions": 8,
             "Visual Art & Design": 7, "Engineering": 4}
    lead = ["Hudson", "Liberty", "Franklin", "Lincoln", "Riverside", "Summit", "Harbor", "Central", "Pioneer", "Beacon"]
    tail = ["Academy", "High School", "Collegiate", "Preparatory", "Institute"]
    for i in range(400):
        b, z = _place(r, (26, 28, 26, 16, 4))
        yield (f"{r.randint(1, 32):02d}{CODE[b]}{200 + i}", f"{r.choice(lead)} {r.choice(tail)} {i + 1}", CODE[b], z,
               int(r.lognormvariate(6.3, 0.6)), round(min(100, max(38, r.gauss(82, 11))), 1),
               round(min(99.5, max(65, r.gauss(89, 5))), 1), _pick(r, areas), _pick(r, {"Yes": 58, "No": 42}))


def subway_ridership(r):
    stations = [("Times Sq-42 St", "Manhattan", 9000), ("Grand Central-42 St", "Manhattan", 7600),
                ("34 St-Herald Sq", "Manhattan", 7100), ("14 St-Union Sq", "Manhattan", 6300),
                ("Fulton St", "Manhattan", 5400), ("125 St", "Manhattan", 2600), ("86 St", "Manhattan", 3100),
                ("161 St-Yankee Stadium", "Bronx", 2100), ("Fordham Rd", "Bronx", 1500), ("3 Av-149 St", "Bronx", 1900),
                ("Atlantic Av-Barclays Ctr", "Brooklyn", 3900), ("Jay St-MetroTech", "Brooklyn", 2900),
                ("Bedford Av", "Brooklyn", 2500), ("Church Av", "Brooklyn", 1300),
                ("Coney Island-Stillwell Av", "Brooklyn", 1000),
                ("Flushing-Main St", "Queens", 4400), ("Jackson Hts-Roosevelt Av", "Queens", 4000),
                ("Jamaica Center", "Queens", 1800), ("Forest Hills-71 Av", "Queens", 1700),
                ("St George", "Staten Island", 700)]
    n = 0
    for name, b, base in stations:
        for d in range(366):
            day = date(2024, 1, 1) + timedelta(days=d)
            share = 0.45 + 0.25 * d / 365
            total = base * (0.62 if day.weekday() >= 5 else 1.0) * r.uniform(0.88, 1.12)
            for method, part in (("omny", share), ("metrocard", 1 - share)):
                n += 1
                riders = int(total * part)
                yield (n, day, name, b, method, riders, int(riders * r.uniform(0.02, 0.09)))


def film_permits(r):
    cats = {"Television": (52, ["Episodic series", "Cable-episodic", "News", "Pilot"]),
            "Film": (17, ["Feature", "Short"]), "Commercial": (13, ["Commercial", "Industrial/Corporate"]),
            "Theater": (8, ["Theater"]), "Still Photography": (6, ["Not Applicable"]), "Student": (4, ["Student Film"])}
    for i in range(1500):
        b, z = _place(r, (47, 5, 32, 14, 2))
        cat = _pick(r, {k: v[0] for k, v in cats.items()})
        begin = _at(r, _day(r))
        yield (600000 + i, _pick(r, {"Shooting Permit": 86, "Theater Load in and Load Outs": 8, "Rigging Permit": 6}),
               begin, begin + timedelta(hours=r.randint(4, 30)), b, cat, r.choice(cats[cat][1]), z)


def business_licenses(r):
    inds = {"Home Improvement Contractor": 24, "Tobacco Retail Dealer": 16, "General Vendor": 12,
            "Electronics Store": 10, "Laundries": 10, "Secondhand Dealer - General": 8, "Sidewalk Cafe": 7,
            "Parking Lot": 5, "Locksmith": 4, "Pawnbroker": 4}
    for i in range(2500):
        b, z = _place(r, (24, 14, 29, 27, 6))
        ind = _pick(r, inds)
        made = _day(r)
        yield (f"{2000000 + i}-DCWP", f"{r.choice(['Metro', 'Empire', 'City', 'Apple', 'Bridge'])} "
               f"{ind.split()[0]} {i + 1}", "Individual" if ind in ("General Vendor", "Locksmith") else "Business",
               _pick(r, {"Active": 57, "Inactive": 34, "Pending": 9}), made, made + timedelta(days=730), ind, b, z)


def rows(table: str) -> Iterator[tuple]:
    # One generator per table, so editing one table does not reshuffle the others.
    return globals()[table](random.Random(f"{SEED}:{table}"))


def manifest() -> dict[str, dict]:
    out = {}
    for t in TABLES:
        h, n = hashlib.sha256(), 0
        for row in rows(t.name):
            assert len(row) == len(t.columns), t.name
            h.update(json.dumps(row, default=str).encode())
            n += 1
        out[t.name] = {"rows": n, "sha256": h.hexdigest()}
    return out
