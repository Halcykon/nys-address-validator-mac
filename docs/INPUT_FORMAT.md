# Input Format Specification — NY Address Validator

Use this document to prepare CSV files for the NY Address Validator.
You can give this document to an LLM as the target specification for a
Power Query (M) or SQL transformation.

All rules in this document come from the validator code
(`app.py`, `validator/pipeline.py`, `validator/normalize.py`).

---

## 1. Summary (the target schema)

Make one CSV file with these columns, in this order:

| Column name | Required | Type | Example | Content |
|---|---|---|---|---|
| `record_id` | Recommended | text | `A-000123` | Your own unique key. The validator keeps it. Use it to join the results back to your data. |
| `house_number` | Yes | text | `123`, `37-15`, `12A` | House number only. |
| `street` | Yes | text | `W 42nd St` | Street name with its direction and suffix. No house number. No unit. |
| `unit` | No | text | `4B` | Apartment, suite, or floor. Value only, or with its label (`Apt 4B`). |
| `city` | Yes, if `zip` is empty | text | `Brooklyn`, `Albany` | Postal city, town, or NYC borough. |
| `zip` | Yes, if `city` is empty | text | `11201`, `06390` | 5-digit ZIP code. |
| `state` | No | text | `NY` | The validator does not use it for matching. |

Give both `city` and `zip` when you can. The validator uses both to find
and fix addresses.

---

## 2. File rules

1. **File type:** `.csv` (or `.txt`), comma-delimited.
2. **Header:** exactly one header row, in row 1. No title rows, notes, or blank rows above the header.
3. **Encoding:** UTF-8 (UTF-8 with BOM is also OK). The validator also reads Windows-1252 and Latin-1.
4. **Quotes:** put a value in double quotes if it contains a comma (for example `"Court St, Rear"`). Write a double quote inside a value as `""`.
5. **One address per row.** Do not put two addresses in one row.
6. **Size:** at most 1,000 MB for each file. You can drop more than one file at a time.
7. **Empty values:** use an empty field. The validator also treats `null`, `none`, and `nan` (any case) as empty. Do not use `N/A`, `-`, `0`, or `unknown`.
8. **Line breaks:** no line breaks inside a value.

---

## 3. Column rules

### 3.1 `house_number`

- Type must be **text**. Do not convert it to a number or a date.
- Keep Queens hyphenated numbers as they are: `37-15`. Excel and Power Query can change `37-15` to a date. Set the column type to Text **before** any other step.
- A letter suffix is OK: `12A`, `12 A`.
- Leading zeros are removed by the validator (`0012` → `12`). You do not have to remove them.
- Do not put the unit here (not `123 Apt 4`).
- Do not put a range here (not `120-124` for a building on Main St). For Queens, a hyphen is part of the number, so `37-15` is correct.
- If the house number is only in the street column (`123 Main St`), you can leave `house_number` empty. The validator moves a number at the start of `street` into the house number.

### 3.2 `street`

- The street name with its direction and suffix: `W 42nd St`, `Saint Paul Street`, `Avenue of the Americas`.
- Any case, any common abbreviation. The validator normalizes these (see section 5).
- No house number (except as described in 3.1). No city, state, or ZIP.
- A unit at the end is OK (`Main St Apt 4B`). The validator moves it to the unit. A separate `unit` column is better.
- **Not checked:** PO boxes (`PO Box 12`) get `PO_BOX`, and addresses in another state get `OUT_OF_STATE`.
- **Not supported:** rural routes (`RR 2 Box 5`), intersections (`Main St & 1st Ave`), and place names without a street address. These rows will be `INCOMPLETE` or `NO_SUCH_STREET`.

### 3.3 `unit`

- Optional. `4B`, `Apt 4B`, `Suite 200`, and `#4B` are all OK.
- The validator does **not** check units. It copies the unit to the output (`std_unit`).

### 3.4 `city`

- The postal city or town (`Albany`, `Ithaca`) or, in NYC, the borough or postal neighborhood (`Brooklyn`, `Bronx`, `Staten Island`, `Astoria`, `Long Island City`, `Flushing`).
- `New York` with a Manhattan ZIP is OK.
- Do **not** put the state name here. If the city is `New York` and the ZIP is not a NYC ZIP, the validator does not treat the row as Manhattan.
- A small typo is OK (`Brookln`). The validator corrects a city that is close to a known city.

### 3.5 `zip`

- Type must be **text**. A ZIP stored as a number loses its leading zero (`06390` becomes `6390`).
- 5 digits is best. The validator also accepts ZIP+4 (`12207-1234`, `122071234`) and keeps only the first 5 digits. It adds a lost leading zero to a 3- or 4-digit value.
- A wrong ZIP is OK. The validator can correct it. An empty ZIP is OK if `city` has a value.

### 3.6 Other columns

- You can keep other columns. The validator copies them to the output without a change.
- The validator adds columns with these names to the output:
  `source_file`, `choose`, `status`, `confidence`, `std_house`, `std_street`,
  `std_unit`, `std_city`, `std_state`, `std_zip`, `std_address`, `county`,
  `latitude`, `longitude`, `bbl`, `bin`, `source`, `reason`, `option_1`,
  `option_2`, `option_3`.
- If an input column has one of these names (any case), the validator
  renames the **input** column to `input_<name>`. For example, your
  `status` column becomes `input_status`. Its values do not change. The
  validator's own columns always keep the names above.
- To make the output easier to read, avoid these names in your input.

---

## 4. Column names and automatic detection

The validator guesses which column is which from the header names. You
can correct each guess on the page, but exact names make the guess
correct every time.

**Use exactly these names:** `house_number`, `street`, `unit`, `city`, `zip`, `state`.

The guess uses **parts of names** for most fields. A different column
can be selected if its name matches one of these rules. Remove or
rename such columns before you export:

| A column name that… | Can be taken as… | Examples to rename |
|---|---|---|
| contains `zip`, `postal`, or `postcode` | ZIP | `postal_flag` |
| contains `unit`, `apt`, or `suite`, or is `address_2` | unit | `unit_price`, `aptitude` |
| contains `house`, `bldg`, or `building_n`, or is `no`, `num`, `number`, `street_no`, or `street_number` | house number | `household_id`, `bldg_type` |
| starts with `street` or `st_name`, contains `road`, or is `address_1` | street | `street_side`, `road_condition` |
| contains `city`, `town`, `borough`, `municipal`, or `place`, or is `boro` | city | `place_of_birth`, `township_code` |
| is `state` or `st` | state | |
| contains `full`, `location`, or `address_line`, or is `address`, `full_address`, or `addr` | full address (one column) | `full_name`, `location_id` |

The validator finds the fields in the order of this table. A column
that is taken for one field is not used again. If the file has a street
column, the full-address guess is not used.

Names are compared without case. Spaces and punctuation count as `_`
(`House Number` = `house_number`).

---

## 5. What you do NOT have to clean

The validator does these steps itself. Do not spend effort on them, and
do not let the transformation change the values in other ways:

- Upper or lower case.
- Extra spaces, periods, and most punctuation.
- Suffixes and directions: `Street`/`St`/`Str`, `Avenue`/`Ave`/`Av`, `West`/`W`, `Boulevard`/`Blvd`, and other USPS forms.
- Numbered streets: `42nd` = `42`, and `5th` = `5` = `Fifth`. Spelled-out
  numbers work only from `First` to `Twelfth`. Write higher numbers as
  digits (`42nd`, not `Forty-second`).
- `Saint`/`St`, `Mount`/`Mt`, `Fort`/`Ft` at the start of a name.
- ZIP+4 and lost leading zeros (section 3.5).
- Typos in the street and city (the validator fixes these, or shows options).

**Do not** "correct" addresses with your own rules before the
validator. For example, do not change street names with a lookup table.
A wrong change before validation can make a wrong address look valid.

---

## 6. Alternative: one address column

If you cannot split the address, give one column named `address`:

| record_id | address |
|---|---|
| A-1 | `123 W 42nd St Apt 4B, New York, NY 10036` |

- Use the order: house number, street, unit, city, state, ZIP.
- Put a comma between the street part and the city.
- Split columns give better results. Use one column only if you must.
- If you also have separate `city` or `zip` columns, keep them. They are used in place of the values that the validator parses from `address`.

---

## 7. Checks to run before you drop the file

Run these checks on the output of your transformation. Each query
must return 0 rows (or 0), except where the comment says otherwise.
The SQL works in DuckDB. Change the file name.

```sql
-- Load as text only (the same way as the validator).
CREATE OR REPLACE TABLE t AS
SELECT * FROM read_csv('my_addresses.csv', all_varchar = true, header = true);

-- 1. Required columns exist (must return 6 rows).
SELECT column_name FROM (DESCRIBE t)
WHERE column_name IN ('record_id','house_number','street','unit','city','zip');

-- 2. Column names that the validator also uses (examine the rows it
--    returns). These columns are renamed to input_<name> in the output.
SELECT column_name FROM (DESCRIBE t)
WHERE lower(column_name) IN ('source_file','choose','status','confidence','std_house',
  'std_street','std_unit','std_city','std_state','std_zip','std_address','county',
  'latitude','longitude','bbl','bin','source','reason','option_1','option_2','option_3');

-- 3. record_id is unique (must return 0 rows).
SELECT record_id, count(*) FROM t GROUP BY 1 HAVING count(*) > 1;

-- 4. ZIP is 5 digits or empty (must return 0 rows).
SELECT * FROM t WHERE coalesce(zip,'') <> '' AND NOT regexp_full_match(zip, '\d{5}');

-- 5. Each row has a ZIP or a city (must return 0 rows).
SELECT * FROM t WHERE coalesce(trim(zip),'') = '' AND coalesce(trim(city),'') = '';

-- 6. Each row has a street (must return 0 rows).
SELECT * FROM t WHERE coalesce(trim(street),'') = '';

-- 7. House number looks like a house number (examine the rows it returns).
--    Allowed: 123, 12A, 37-15, 37-15A.
SELECT * FROM t
WHERE coalesce(house_number,'') <> ''
  AND NOT regexp_full_match(upper(trim(house_number)), '\d+[A-Z]?(-\d+[A-Z]?)?');

-- 8. Dates in the house number: a sign that Excel or Power Query
--    changed "37-15" (must return 0 rows).
SELECT * FROM t WHERE regexp_matches(house_number, '\d{1,4}[/-]\d{1,2}[/-]\d{2,4}')
                   OR regexp_matches(house_number, '^[A-Za-z]{3}-\d{2}$');

-- 9. House number repeated at the start of the street (examine the rows).
SELECT * FROM t WHERE house_number <> '' AND starts_with(trim(street), house_number || ' ');

-- 10. Placeholder values in place of empty fields (must return 0 rows).
SELECT * FROM t
WHERE upper(trim(street)) IN ('N/A','NA','-','0','UNKNOWN','TBD')
   OR upper(trim(city))   IN ('N/A','NA','-','0','UNKNOWN','TBD')
   OR upper(trim(zip))    IN ('N/A','NA','-','0','00000','UNKNOWN');
```

---

## 8. Prompt for an LLM

Copy this text into the LLM, together with sections 1 to 7 of this
document and a sample of your source data (column names and about 10
rows, with personal data removed).

> You are writing a [Power Query M script | SQL query for <your
> database>]. The output must be one table that matches the target
> schema in section 1 of the specification below, and every rule in
> sections 2 to 6.
>
> Requirements:
> 1. Set every output column to type **text**. Set the types before any
>    other step, so that no value is converted to a number or a date.
> 2. Output the columns in this order and with these exact names:
>    `record_id, house_number, street, unit, city, zip, state`.
>    Do not output other columns, unless I ask for them.
> 3. Split the source fields into these columns. Do not correct,
>    abbreviate, or expand street names, and do not change the case.
>    Only move text between columns, trim spaces, and remove empty
>    placeholders (section 2, rule 7).
> 4. Keep Queens hyphenated house numbers (`37-15`) as text.
> 5. Keep ZIP codes as 5-character text with leading zeros.
> 6. If a source row has more than one address, output one row for each
>    address and keep the same `record_id` with a suffix (`-1`, `-2`).
> 7. After the script, list each assumption that you made about my
>    source columns.
>
> My source columns are: <paste column names>
> Sample rows: <paste about 10 rows>

Then run the checks in section 7 on the result.
