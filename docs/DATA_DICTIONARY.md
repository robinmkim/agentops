# Data dictionary

**Every row is synthetic.** `src/agentops/fixtures.py` generates them from a fixed seed. No rows were copied from any public dataset, and nothing here describes the real city.

Only the shape comes from public data. On 23 December 2026 the column names were compared with the field names in each public dataset's catalog metadata. Columns marked † are not field names in the public dataset: they were added or renamed to keep the fixtures small. Data types and stored values were not compared.

Boroughs are stored differently from table to table (`BROOKLYN`, `Brooklyn`, `K`, `3`). That is deliberate, since the critic's main job is to repair such mismatches.

## service_requests_311

One row per 311 service request or complaint made by the public to a city agency. 6,000 rows. Modelled on [311 Service Requests from 2020 to Present](https://data.cityofnewyork.us/d/erm2-nwe9).

| Column | Type | Meaning |
|---|---|---|
| `unique_key` | bigint | Unique id of the service request |
| `created_date` | timestamp | When the request was created, opened or filed |
| `closed_date` | timestamp | When the request was closed or resolved; null while not closed |
| `agency` | text | Acronym of the responding city agency, such as NYPD or HPD |
| `complaint_type` | text | Topic of the complaint |
| `descriptor` | text | Further detail on the complaint type |
| `incident_zip` | text | Zip code of the incident |
| `borough` | text | Borough of the incident |
| `status` | text | Current status of the request |
| `open_data_channel_type` | text | Channel used to submit the request: phone, online or mobile |

## restaurant_inspections

One row per food safety inspection of a restaurant. A restaurant is inspected many times. 2,697 rows. Modelled on [DOHMH New York City Restaurant Inspection Results](https://data.cityofnewyork.us/d/43nn-pn8j).

| Column | Type | Meaning |
|---|---|---|
| `inspection_id` † | bigint | Unique id of the inspection |
| `camis` | bigint | Permanent id of the restaurant |
| `dba` | text | Restaurant name (doing business as) |
| `boro` | text | Borough of the restaurant |
| `zipcode` | text | Zip code of the restaurant |
| `cuisine_description` | text | Cuisine served |
| `inspection_date` | date | Date of the inspection |
| `violation_code` | text | Code of the main violation cited; null when none |
| `critical_flag` | text | Whether the violation is critical: Critical or Not Critical |
| `score` | integer | Inspection score; lower is better |
| `grade` | text | Letter grade A, B or C; null when not graded |

## motor_vehicle_collisions

One row per police reported traffic crash or car accident. 4,000 rows. Modelled on [Motor Vehicle Collisions - Crashes](https://data.cityofnewyork.us/d/h9gi-nx95).

| Column | Type | Meaning |
|---|---|---|
| `collision_id` | bigint | Unique id of the crash |
| `crash_date` | date | Date of the crash |
| `crash_hour` † | integer | Hour of day of the crash, 0 to 23 |
| `borough` | text | Borough of the crash; null when not recorded |
| `zip_code` | text | Zip code of the crash |
| `number_of_persons_injured` | integer | Number of people injured |
| `number_of_persons_killed` | integer | Number of people killed; deaths, fatalities |
| `number_of_pedestrians_injured` | integer | Number of pedestrians injured |
| `number_of_cyclist_injured` | integer | Number of cyclists injured |
| `contributing_factor_vehicle_1` | text | Contributing factor or cause for the first vehicle |
| `vehicle_type_code1` | text | Type of the first vehicle |

## nypd_complaints

One row per crime or offense reported to the police. 4,000 rows. Modelled on [NYPD Complaint Data Historic](https://data.cityofnewyork.us/d/qgea-i56i).

| Column | Type | Meaning |
|---|---|---|
| `cmplnt_num` | bigint | Unique id of the crime complaint |
| `cmplnt_fr_dt` | date | Date the offense occurred |
| `boro_nm` | text | Borough where the offense occurred |
| `addr_pct_cd` | integer | Police precinct |
| `ofns_desc` | text | Description of the offense |
| `law_cat_cd` | text | Level of offense: FELONY, MISDEMEANOR or VIOLATION |
| `crm_atpt_cptd_cd` | text | Whether the crime was COMPLETED or ATTEMPTED |
| `prem_typ_desc` | text | Type of premises where the offense occurred |

## dob_permits

One row per construction permit issued by the Department of Buildings. 2,500 rows. Modelled on [DOB Permit Issuance](https://data.cityofnewyork.us/d/ipu4-2q9a).

| Column | Type | Meaning |
|---|---|---|
| `permit_id` † | bigint | Unique id of the permit |
| `borough` | text | Borough of the building |
| `zip_code` | text | Zip code of the building |
| `job_type` | text | Job type code: NB new building, DM demolition, A1 A2 A3 alterations |
| `permit_status` | text | Status of the permit |
| `issuance_date` | date | Date the permit was issued |
| `expiration_date` | date | Date the permit expires |
| `owner_business_type` † | text | Kind of owner |
| `estimated_cost` † | numeric | Estimated job cost in dollars |

## hpd_violations

One row per housing violation issued to a residential building by HPD. 4,000 rows. Modelled on [Housing Maintenance Code Violations](https://data.cityofnewyork.us/d/wvxf-dwi5).

| Column | Type | Meaning |
|---|---|---|
| `violationid` | bigint | Unique id of the housing violation |
| `buildingid` | bigint | Id of the building |
| `boro` | text | Borough of the building |
| `zip` | text | Zip code of the building |
| `violation_class` † | text | Hazard class: A non-hazardous, B hazardous, C immediately hazardous |
| `inspectiondate` | date | Date of the inspection |
| `category` † | text | Subject of the violation |
| `violationstatus` | text | Whether the violation is open or closed |
| `rentimpairing` | text | Y when the violation is rent impairing, otherwise N |

## street_trees

One row per street tree surveyed. 5,000 rows. Modelled on [2015 Street Tree Census - Tree Data](https://data.cityofnewyork.us/d/uvpi-gqnh).

| Column | Type | Meaning |
|---|---|---|
| `tree_id` | bigint | Unique id of the tree |
| `survey_date` † | date | Date the tree was surveyed |
| `tree_dbh` | integer | Trunk diameter in inches |
| `status` | text | Whether the tree is alive, dead or a stump |
| `health` | text | Health of the tree: Good, Fair or Poor; null unless alive |
| `spc_common` | text | Common name of the species |
| `sidewalk` | text | Sidewalk condition next to the tree: Damage or NoDamage |
| `boroname` | text | Borough of the tree |
| `zipcode` | text | Zip code of the tree |
| `nta_name` | text | Neighborhood of the tree |

## property_sales

One row per real estate sale or transfer of a property. A sale price of 0 is a transfer without payment. 2,500 rows. Modelled on [NYC Citywide Rolling Calendar Sales](https://data.cityofnewyork.us/d/usep-8jbt).

| Column | Type | Meaning |
|---|---|---|
| `sale_id` † | bigint | Unique id of the sale |
| `borough` | integer | Borough code: 1 Manhattan, 2 Bronx, 3 Brooklyn, 4 Queens, 5 Staten Island |
| `neighborhood` | text | Neighborhood of the property |
| `building_class_category` | text | Building category of the property |
| `zip_code` | text | Zip code of the property |
| `residential_units` | integer | Number of residential units |
| `gross_square_feet` | integer | Gross floor area in square feet |
| `year_built` | integer | Year the building was built |
| `sale_price` | numeric | Sale price in dollars |
| `sale_date` | date | Date of the sale |

## high_schools

One row per public high school. 400 rows. Modelled on [2019 DOE High School Directory](https://data.cityofnewyork.us/d/uq7m-95z8).

| Column | Type | Meaning |
|---|---|---|
| `dbn` | text | Unique id of the school |
| `school_name` | text | Name of the school |
| `boro` | text | Borough code: M Manhattan, X Bronx, K Brooklyn, Q Queens, R Staten Island |
| `zip` | text | Zip code of the school |
| `total_students` | integer | Number of students enrolled; enrollment |
| `graduation_rate` | numeric | Graduation rate as a percentage from 0 to 100 |
| `attendance_rate` | numeric | Attendance rate as a percentage from 0 to 100 |
| `interest` † | text | Main program interest area of the school |
| `shared_space` | text | Whether the school shares its building: Yes or No |

## subway_ridership

One row per subway station, day and payment method, with the riders counted that day in 2024. 14,640 rows. Modelled on [MTA Subway Hourly Ridership: 2020-2024](https://data.ny.gov/d/wujg-7c2s).

| Column | Type | Meaning |
|---|---|---|
| `row_id` † | bigint | Unique id of the row |
| `transit_date` † | date | Date of the ridership |
| `station_complex` | text | Name of the subway station |
| `borough` | text | Borough of the station |
| `payment_method` | text | Fare payment method: omny or metrocard |
| `ridership` | integer | Number of riders entering the station |
| `transfers` | integer | Number of riders who transferred from a bus |

## film_permits

One row per permit for filming on location in the city. 1,500 rows. Modelled on [Film Permits](https://data.cityofnewyork.us/d/tg4x-b46p).

| Column | Type | Meaning |
|---|---|---|
| `eventid` | bigint | Unique id of the film permit |
| `eventtype` | text | Type of permit event |
| `startdatetime` | timestamp | When the filming starts |
| `enddatetime` | timestamp | When the filming ends |
| `borough` | text | Borough of the filming |
| `category` | text | Production category |
| `subcategoryname` | text | Production subcategory |
| `zipcode` † | text | Zip code of the filming |

## business_licenses

One row per license issued to a business by the consumer protection agency. 2,500 rows. Modelled on [Issued Licenses](https://data.cityofnewyork.us/d/w7w3-xahh).

| Column | Type | Meaning |
|---|---|---|
| `license_nbr` | text | Unique license number |
| `business_name` | text | Name of the business |
| `license_type` | text | Whether the license is for a Business or an Individual |
| `license_status` | text | Status of the license |
| `license_creation_date` | date | Date the license was created or issued |
| `lic_expir_dd` | date | Date the license expires |
| `industry` † | text | Industry of the business |
| `address_borough` | text | Borough of the business |
| `address_zip` | text | Zip code of the business |
