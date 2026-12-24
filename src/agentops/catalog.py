"""Data dictionary for the 12 fixture tables.

This is the single source of truth for DDL, retrieval documents and the SQL
allowlist. Table and column names imitate public NYC Open Data datasets (see
docs/DATA_DICTIONARY.md); every row is synthetic.

Boroughs are deliberately encoded differently per table, because the public
datasets do the same. That inconsistency is the main thing the critic repairs.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class Table:
    name: str
    title: str
    description: str
    primary_key: str
    # Column counted when a question asks for the number of entities rather than rows.
    entity: tuple[str, str]
    # Column used when a question gives a date without saying which date.
    date_column: str | None
    columns: tuple[Column, ...]

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


def _t(name, title, description, pk, entity, date, cols) -> Table:
    return Table(name, title, description, pk, entity, date, tuple(Column(*c) for c in cols))


TABLES: tuple[Table, ...] = (
    _t("service_requests_311", "311 service requests",
       "One row per 311 service request or complaint made by the public to a city agency.",
       "unique_key", ("service request", "unique_key"), "created_date", [
        ("unique_key", "bigint", "Unique id of the service request"),
        ("created_date", "timestamp", "When the request was created, opened or filed"),
        ("closed_date", "timestamp", "When the request was closed or resolved; null while not closed"),
        ("agency", "text", "Acronym of the responding city agency, such as NYPD or HPD"),
        ("complaint_type", "text", "Topic of the complaint"),
        ("descriptor", "text", "Further detail on the complaint type"),
        ("incident_zip", "text", "Zip code of the incident"),
        ("borough", "text", "Borough of the incident"),
        ("status", "text", "Current status of the request"),
        ("open_data_channel_type", "text", "Channel used to submit the request: phone, online or mobile"),
    ]),
    _t("restaurant_inspections", "Restaurant inspection results",
       "One row per food safety inspection of a restaurant. A restaurant is inspected many times.",
       "inspection_id", ("restaurant", "camis"), "inspection_date", [
        ("inspection_id", "bigint", "Unique id of the inspection"),
        ("camis", "bigint", "Permanent id of the restaurant"),
        ("dba", "text", "Restaurant name (doing business as)"),
        ("boro", "text", "Borough of the restaurant"),
        ("zipcode", "text", "Zip code of the restaurant"),
        ("cuisine_description", "text", "Cuisine served"),
        ("inspection_date", "date", "Date of the inspection"),
        ("violation_code", "text", "Code of the main violation cited; null when none"),
        ("critical_flag", "text", "Whether the violation is critical: Critical or Not Critical"),
        ("score", "integer", "Inspection score; lower is better"),
        ("grade", "text", "Letter grade A, B or C; null when not graded"),
    ]),
    _t("motor_vehicle_collisions", "Motor vehicle collisions",
       "One row per police reported traffic crash or car accident.",
       "collision_id", ("collision", "collision_id"), "crash_date", [
        ("collision_id", "bigint", "Unique id of the crash"),
        ("crash_date", "date", "Date of the crash"),
        ("crash_hour", "integer", "Hour of day of the crash, 0 to 23"),
        ("borough", "text", "Borough of the crash; null when not recorded"),
        ("zip_code", "text", "Zip code of the crash"),
        ("number_of_persons_injured", "integer", "Number of people injured"),
        ("number_of_persons_killed", "integer", "Number of people killed; deaths, fatalities"),
        ("number_of_pedestrians_injured", "integer", "Number of pedestrians injured"),
        ("number_of_cyclist_injured", "integer", "Number of cyclists injured"),
        ("contributing_factor_vehicle_1", "text", "Contributing factor or cause for the first vehicle"),
        ("vehicle_type_code1", "text", "Type of the first vehicle"),
    ]),
    _t("nypd_complaints", "NYPD crime complaints",
       "One row per crime or offense reported to the police.",
       "cmplnt_num", ("crime", "cmplnt_num"), "cmplnt_fr_dt", [
        ("cmplnt_num", "bigint", "Unique id of the crime complaint"),
        ("cmplnt_fr_dt", "date", "Date the offense occurred"),
        ("boro_nm", "text", "Borough where the offense occurred"),
        ("addr_pct_cd", "integer", "Police precinct"),
        ("ofns_desc", "text", "Description of the offense"),
        ("law_cat_cd", "text", "Level of offense: FELONY, MISDEMEANOR or VIOLATION"),
        ("crm_atpt_cptd_cd", "text", "Whether the crime was COMPLETED or ATTEMPTED"),
        ("prem_typ_desc", "text", "Type of premises where the offense occurred"),
    ]),
    _t("dob_permits", "Building permits",
       "One row per construction permit issued by the Department of Buildings.",
       "permit_id", ("permit", "permit_id"), "issuance_date", [
        ("permit_id", "bigint", "Unique id of the permit"),
        ("borough", "text", "Borough of the building"),
        ("zip_code", "text", "Zip code of the building"),
        ("job_type", "text", "Job type code: NB new building, DM demolition, A1 A2 A3 alterations"),
        ("permit_status", "text", "Status of the permit"),
        ("issuance_date", "date", "Date the permit was issued"),
        ("expiration_date", "date", "Date the permit expires"),
        ("owner_business_type", "text", "Kind of owner"),
        ("estimated_cost", "numeric", "Estimated job cost in dollars"),
    ]),
    _t("hpd_violations", "Housing maintenance code violations",
       "One row per housing violation issued to a residential building by HPD.",
       "violationid", ("violation", "violationid"), "inspectiondate", [
        ("violationid", "bigint", "Unique id of the housing violation"),
        ("buildingid", "bigint", "Id of the building"),
        ("boro", "text", "Borough of the building"),
        ("zip", "text", "Zip code of the building"),
        ("violation_class", "text", "Hazard class: A non-hazardous, B hazardous, C immediately hazardous"),
        ("inspectiondate", "date", "Date of the inspection"),
        ("category", "text", "Subject of the violation"),
        ("violationstatus", "text", "Whether the violation is open or closed"),
        ("rentimpairing", "text", "Y when the violation is rent impairing, otherwise N"),
    ]),
    _t("street_trees", "Street tree census",
       "One row per street tree surveyed.",
       "tree_id", ("tree", "tree_id"), "survey_date", [
        ("tree_id", "bigint", "Unique id of the tree"),
        ("survey_date", "date", "Date the tree was surveyed"),
        ("tree_dbh", "integer", "Trunk diameter in inches"),
        ("status", "text", "Whether the tree is alive, dead or a stump"),
        ("health", "text", "Health of the tree: Good, Fair or Poor; null unless alive"),
        ("spc_common", "text", "Common name of the species"),
        ("sidewalk", "text", "Sidewalk condition next to the tree: Damage or NoDamage"),
        ("boroname", "text", "Borough of the tree"),
        ("zipcode", "text", "Zip code of the tree"),
        ("nta_name", "text", "Neighborhood of the tree"),
    ]),
    _t("property_sales", "Property sales",
       "One row per real estate sale or transfer of a property. A sale price of 0 is a transfer without payment.",
       "sale_id", ("sale", "sale_id"), "sale_date", [
        ("sale_id", "bigint", "Unique id of the sale"),
        ("borough", "integer", "Borough code: 1 Manhattan, 2 Bronx, 3 Brooklyn, 4 Queens, 5 Staten Island"),
        ("neighborhood", "text", "Neighborhood of the property"),
        ("building_class_category", "text", "Building category of the property"),
        ("zip_code", "text", "Zip code of the property"),
        ("residential_units", "integer", "Number of residential units"),
        ("gross_square_feet", "integer", "Gross floor area in square feet"),
        ("year_built", "integer", "Year the building was built"),
        ("sale_price", "numeric", "Sale price in dollars"),
        ("sale_date", "date", "Date of the sale"),
    ]),
    _t("high_schools", "High school directory",
       "One row per public high school.",
       "dbn", ("school", "dbn"), None, [
        ("dbn", "text", "Unique id of the school"),
        ("school_name", "text", "Name of the school"),
        ("boro", "text", "Borough code: M Manhattan, X Bronx, K Brooklyn, Q Queens, R Staten Island"),
        ("zip", "text", "Zip code of the school"),
        ("total_students", "integer", "Number of students enrolled; enrollment"),
        ("graduation_rate", "numeric", "Graduation rate as a percentage from 0 to 100"),
        ("attendance_rate", "numeric", "Attendance rate as a percentage from 0 to 100"),
        ("interest", "text", "Main program interest area of the school"),
        ("shared_space", "text", "Whether the school shares its building: Yes or No"),
    ]),
    _t("subway_ridership", "Subway daily ridership",
       "One row per subway station, day and payment method, with the riders counted that day in 2024.",
       "row_id", ("station", "station_complex"), "transit_date", [
        ("row_id", "bigint", "Unique id of the row"),
        ("transit_date", "date", "Date of the ridership"),
        ("station_complex", "text", "Name of the subway station"),
        ("borough", "text", "Borough of the station"),
        ("payment_method", "text", "Fare payment method: omny or metrocard"),
        ("ridership", "integer", "Number of riders entering the station"),
        ("transfers", "integer", "Number of riders who transferred from a bus"),
    ]),
    _t("film_permits", "Film permits",
       "One row per permit for filming on location in the city.",
       "eventid", ("film permit", "eventid"), "startdatetime", [
        ("eventid", "bigint", "Unique id of the film permit"),
        ("eventtype", "text", "Type of permit event"),
        ("startdatetime", "timestamp", "When the filming starts"),
        ("enddatetime", "timestamp", "When the filming ends"),
        ("borough", "text", "Borough of the filming"),
        ("category", "text", "Production category"),
        ("subcategoryname", "text", "Production subcategory"),
        ("zipcode", "text", "Zip code of the filming"),
    ]),
    _t("business_licenses", "Business licenses",
       "One row per license issued to a business by the consumer protection agency.",
       "license_nbr", ("license", "license_nbr"), "license_creation_date", [
        ("license_nbr", "text", "Unique license number"),
        ("business_name", "text", "Name of the business"),
        ("license_type", "text", "Whether the license is for a Business or an Individual"),
        ("license_status", "text", "Status of the license"),
        ("license_creation_date", "date", "Date the license was created or issued"),
        ("lic_expir_dd", "date", "Date the license expires"),
        ("industry", "text", "Industry of the business"),
        ("address_borough", "text", "Borough of the business"),
        ("address_zip", "text", "Zip code of the business"),
    ]),
)

BY_NAME: dict[str, Table] = {t.name: t for t in TABLES}
SCHEMA = "nyc"


def card(table: Table) -> str:
    """Schema card: the text a model sees for one table."""
    cols = "\n".join(f"  {c.name} {c.type} -- {c.description}" for c in table.columns)
    return f"TABLE {table.name} ({table.title}). {table.description}\n{cols}"
