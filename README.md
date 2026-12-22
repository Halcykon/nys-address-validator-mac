# NY Address Validator (Mac)

A local tool that checks New York State addresses in CSV files.

- It marks each address **VALID** (the address is in the official data).
- It fixes typos and format errors when one fix is clear (**FIXED**).
- It shows up to 3 options when the fix is not clear (**REVIEW**). You choose.
- It marks a street name that only sounds like a real street ("Lucaut Ln"
  for "Lookout Ln") as **REVIEW**. It never fixes these automatically.
- When it finds no good match, it tells you why:
  - **HOUSE_NOT_FOUND**: the street exists, but the house number is not in
    the data. The address can be real (for example, a new building).
  - **NO_SUCH_STREET**: no street with that name, or a similar name, in that
    ZIP or city. This is most likely a bad address.
  - **INCOMPLETE**: no house number, no street, or no ZIP and no city.
- Two kinds of rows are not checked, because the reference data does not
  have them:
  - **OUT_OF_STATE**: an address in another state ("..., HOBOKEN NJ 07030").
    It is still deliverable: mail it as written.
  - **PO_BOX**: a PO Box ("PO BOX 12"). It can be a good mailing address.

The tool cannot say if an address gets mail. Only USPS can say that. The
NYS data has no PO boxes, and it does not have all new buildings.

All work stays on your computer. The tool does not send data to the internet.

## Tested data versions

This tool is tested only with the data releases below. The NYS and NYC
offices can change the file layout, the column names, or the download
links in a new release. If you use a newer release and the build or the
results look wrong, compare it with these releases first.

| Data | Release tested | Size |
|---|---|---|
| NYS Address Points CSV (`NYS_Address_Points_1697399394052367701.csv`) | downloaded 2026-12-11 | 5,626,480 records, 62 columns, x/y in UTM 18N |
| NYC PAD (`bobaadr.txt`, `snd26Ccow.txt`) | 26C, downloaded 2026-12-11 | 1,325,025 address rows, 121,069 street names |

## What "VALID" means

VALID means that the address is in the official New York State address point
data (NYS SAM). VALID does not mean that USPS can deliver mail to the address.
The tool does not check apartment or unit numbers. It copies them to the output.

## Easiest setup: the portable ZIP (recommended)

The portable ZIP has its own small Python (for Apple silicon and for Intel
Macs). You do not install Python, and you do not need an admin password.
Nothing is installed in macOS. You need macOS 12 (Monterey) or newer.

1. Get the tool. Use one of these two ways:
   - **Way A (no macOS warnings):** Open **Terminal** (in Applications,
     Utilities). Copy this line, paste it into Terminal, and press Return:

     ```
     curl -fL https://github.com/Halcykon/nys-address-validator-mac/releases/download/mac-portable/NY-Address-Validator-Mac.zip -o /tmp/nyav.zip && ditto -x -k /tmp/nyav.zip ~/Documents && open ~/Documents/"NY Address Validator"
     ```

     It downloads the ZIP (about 35 MB), unzips it to your Documents
     folder, and opens the folder **NY Address Validator** in Finder.
   - **Way B (browser):** Download
     https://github.com/Halcykon/nys-address-validator-mac/releases/download/mac-portable/NY-Address-Validator-Mac.zip.
     Double-click the ZIP in your Downloads folder. Move the folder
     **NY Address Validator** to your Documents folder.
2. In the folder, double-click **Start Validator.command**. A Terminal
   window opens (keep it open), and your browser shows the setup page.

   With Way B, macOS can show "Apple could not verify ... is free of
   malware" on the first double-click. Then click **Done**, open
   **System Settings**, **Privacy & Security**, scroll down, and click
   **Open Anyway** next to "Start Validator.command". You do this one
   time only. The tool then removes the warning from its other files. If
   macOS asks for a password that you do not have, use Way A.
3. On the setup page, click the buttons in this order:
   1. **Install packages**: downloads DuckDB, Streamlit, and the other
      packages from pypi.org (about 150 MB, 1 to 3 minutes).
   2. **Download and build**: downloads the NYS Address Points CSV
      (about 1.6 GB) and builds the database (several minutes). If you
      already have the CSV or .gdb file, click **Choose the file...**
      instead.
   3. **Download and add PAD**: adds the NYC data.
4. Click **Open the validator**.

After the setup, **Start Validator.command** opens the validator directly.
To get new quarterly data or a new version of the tool, double-click
**Setup and Update.command**, or click the "setup and update page" link in
the validator sidebar. **Update the tool** keeps your data and your
packages.

If a download button fails on your network, download the file in the
browser (see "Setup" step 5 and "NYC PAD" below) and click **Choose the
file...** on the setup page.

The sections below are for the normal version, which uses a Python that
is installed on the Mac.

## Requirements

- macOS 12 (Monterey) or newer, on an Apple silicon (M1 or newer) or an Intel Mac.
- Python 3.10 or newer from python.org. The Python that comes with macOS is
  too old, and the tool does not use it.
- About 2 GB of free disk space for the statewide data.

This is the Mac version of the tool. The Windows version is in the
`nys-address-validator` repository.

## Setup (one time)

1. Install Python:
   1. Go to https://www.python.org/downloads/macos/ and download the
      newest "macOS 64-bit universal2 installer" for Python 3.13 (or newer).
   2. Open the downloaded `.pkg` file and do the steps of the installer.
      The installer asks for your Mac password. If you do not have admin
      rights on your Mac, ask your IT department to install Python.
2. Get the tool:
   1. On the GitHub page of this repository, click **Code**, then
      **Download ZIP**.
   2. Double-click the ZIP file in your Downloads folder. This makes a
      folder, for example `nys-address-validator-mac-main`.
   3. Move the folder to a permanent location, for example your
      Documents folder.
3. Allow the launchers to open (one time only). macOS blocks files from
   the internet that are not from the App Store. Do these steps:
   1. Open **Terminal** (in Applications, Utilities).
   2. Type `xattr -dr com.apple.quarantine ` (with a space at the end). Do
      not press Return yet.
   3. Drag the tool folder from Finder into the Terminal window. Then
      press Return. You see no message. This is correct.
   4. Close Terminal.

   If you do not do step 3, macOS shows "Apple could not verify ... is
   free of malware" when you double-click a launcher. Then click **Done**,
   open **System Settings**, **Privacy & Security**, scroll down, and
   click **Open Anyway** next to the name of the file.
4. Double-click **Start Validator.command**. A Terminal window opens. If
   macOS asks if Terminal can get access to files in your Documents
   folder, click **Allow**. On the first start, it installs the Python packages into the `.venv`
   folder (1-2 minutes). Then your browser opens the tool. The tool uses a
   small **synthetic** sample database until you do step 5.
5. Get the real statewide data:
   1. Go to the NYS GIS Resource Hub, NYS Address Points page:
      https://gis.ny.gov/streets-addresses
      (About the data: https://gis.ny.gov/streets-addresses-faqs)
   2. The direct statewide download on that page is a file geodatabase
      (.gdb), not a CSV. To get a **CSV**, open the "NYS Address Points"
      dataset on the hub
      (https://data.gis.ny.gov/datasets/dfa176b4cf284539812c05478dc028d2/about),
      click **Download**, and select CSV. To download only the counties
      that you need, apply a filter first
      (https://gis.ny.gov/how-download-filtered-data-nys-gis-resource-hub).
   3. Double-click **Build Reference.command**. A Terminal window opens and
      asks for the file. Drag the downloaded CSV file from Finder into the
      Terminal window, then press Return. This makes
      `data/ny_addresses.duckdb`. It can take several minutes.
      If you have only the .gdb file: unzip it and drag the `.gdb` folder
      into the window. The first time, the build downloads the DuckDB
      spatial extension, so it needs an internet connection.
6. Close the validator window and double-click **Start Validator.command**
   again. The sidebar shows the new data and its date.

If some rows in the CSV file are damaged (for example, a stray quote character),
the build skips them and shows how many it skipped, with examples. If the file
has x/y coordinates in meters (UTM zone 18N or Web Mercator), the build changes
them to latitude and longitude.

If the build script cannot find the columns, it shows the column names. Then
give the names yourself. In Terminal, in the tool folder, type for example:

```
.venv/bin/python scripts/build_reference.py file.csv --map house=AddressNumber --map zip=ZipCode
```

7. Optional, for NYC: add the NYC PAD file (see "NYC PAD" below).

Update the data each quarter: do step 5 again. Then do step 7 again,
because step 5 makes a new database file.

### To stop the validator

Close the Terminal window of **Start Validator.command**. If Terminal asks
"Do you want to terminate running processes in this window?", click
**Terminate**. Closing the browser tab does not stop the validator.

### If a launcher opens in a text editor

The file lost its "executable" setting, for example because a program
unzipped it in a different way. Do these steps:

1. Open **Terminal**.
2. Type `chmod +x ` (with a space at the end). Drag all the `.command`
   files into the Terminal window. Press Return.
3. Double-click the launcher again.

### Update the tool (no Git necessary)

Double-click **Update Validator.command**. It downloads the newest version from
GitHub and copies the new program files over the old ones. It does not change
the `data` folder (your databases), the `.venv` folder (your packages) or the
`python` folder (portable version). If `requirements.txt` changed, it installs
the packages again. Admin rights and Git are not necessary.

- Close the validator first (close its Terminal window). The update stops if
  the validator is open.
- If your folder came from an older ZIP and does not have
  **Update Validator.command**, download only that file from GitHub (open the
  file on GitHub, then click **Download raw file**) into the folder. In
  Terminal, type `chmod +x ` (with a space at the end), drag the file into the
  window, and press Return. Then double-click it. It gets the rest of the
  update program by itself.
- If the download fails on your network, download
  https://github.com/Halcykon/nys-address-validator-mac/archive/refs/heads/main.zip
  in your browser. Then, in Terminal, type `cd ` (with a space at the end),
  drag the tool folder into the window, and press Return. Type
  `./Update\ Validator.command ` (with a space at the end), drag the ZIP file
  into the window, and press Return.
- The update does not delete files. A file that the new version does not
  use any more stays in the folder and does no harm.

### If you see "No module named duckdb"

The packages are not in the `.venv` folder. A `pip install` that you type
in Terminal puts them in a different Python. Do these steps:

1. Open **Terminal**. Type `cd ` (with a space at the end), drag the tool
   folder into the window, and press Return.
2. Type: `.venv/bin/python -m pip install -r requirements.txt` and press Return.
3. Double-click **Start Validator.command** again.

If step 2 shows "do not match the hashes", type the command again with
`--no-cache-dir` after `install`. If step 2 fails in a different way,
delete the `.venv` folder and double-click **Start Validator.command**. It
makes a new `.venv` folder and installs the packages.
Start Validator.command also installs the packages again when one of them
is missing, and makes a new `.venv` folder after a Python upgrade.

## How to use

Tip: double-click **Make Desktop Shortcut.command** one time. It puts a
**NY Address Validator** shortcut with the validator icon on your desktop (no
admin password). The shortcut does the same as **Start Validator.command**. If
you move the folder, run it again.

1. Double-click **Start Validator.command**. Your browser shows a progress bar
   while the validator starts (usually 5-30 seconds), then opens the validator.
   Streamlit does not ask for an email address.
2. Drag one or more CSV files into the drop zone. (In Terminal, you can also
   give the files to the launcher: `./Start\ Validator.command a.csv b.csv`.
   The validator opens with these files.)
3. Check the column selections. The tool guesses them from the header names. When a new file has the same column names as an earlier file, the tool uses the columns that you selected for that file.
4. Click **Validate**. The page shows the rows done, the speed (rows per second), and the time left. The run continues if you close the browser tab. To see it again, open http://localhost:8501. Do not close the Terminal window of the validator.
5. Make a choice for the REVIEW rows in one of the three tabs:
   - **Review one by one**: your address is next to Match 1-3. Click a choice, or press its key. Each choice saves the row and opens the next row that needs a choice.
     - Keys: **1**, **2**, **3** = Match 1-3 · **4** = keep as entered · **5** = reject · **←** = back · **→** = skip · **Cmd+Z** = undo the last choice (also for bulk choices).
     - Press **?** (or click **Shortcuts**) to see all keys in a window. **Esc** closes it.
     - A yellow **Check with care** box shows on rows where the house number, street or town changes. Look at these before you press a key.
   - **Bulk choices** for 25 rows or more ask you to confirm first. The window shows the first rows.
   - **Download CSV** and **Download Excel** make the file when you click, so the file always has your newest choices.
     - The keys do not work while the cursor is in a text box. Click an empty area of the page first.
   - **Continue later**: the tool saves your choices on this computer (`data/review_saves`) after each choice. Drop the same files again, click **Validate**, then click **Continue where I stopped**. The saved choices are only for those exact files and columns.
   - **Bulk choices**: the REVIEW rows are in groups of the same problem. Accept Match 1 for a whole group, keep a whole group as entered, or click **Review these**.
   - **All rows (table)**: select a value in the **✏️ Your choice** column, then click **Save my choices**.
6. Click **Download CSV**, or **Prepare Excel file** and then **Download Excel**. The Excel file has separate sheets for REVIEW, HOUSE_NOT_FOUND, NO_SUCH_STREET, and INCOMPLETE rows.

### Save the results to a folder automatically

1. In the sidebar, under **Save results**, paste a folder path, for example `/Volumes/share/addresses` or `/Users/you/Documents/results`. To get the path, select the folder in Finder and press **Option+Command+C**. For a network share, connect to it in Finder first (**Go > Connect to Server**), so that it is in `/Volumes`.
2. Turn on **Save the results to this folder after each run**.
3. When a run ends, the tool writes `<input file>_validated_<date>_<time>.csv` to that folder. You do not have to click Download.
4. After you make REVIEW choices, click **💾 Save to my folder**. The tool replaces the file of this run with a file that has your choices.

The tool keeps the folder, the on/off setting, and the column selections in `data/settings.json`. Updates do not change the `data` folder.

## Best input format

The full specification is in [docs/INPUT_FORMAT.md](docs/INPUT_FORMAT.md).
It has the column rules, checks to run before you drop a file, and a
prompt that you can give to an LLM to write a Power Query or SQL
transformation.

Use split columns if you can. They give the best results:

| house_number | street | apt | city | zip |
|---|---|---|---|---|
| 123 | Main St | 4B | Albany | 12207 |

One full-address column also works ("123 Main St Apt 4B, Albany NY 12207").
Put a comma after the street line, and between the city and the state if you
can ("123 Main St, Apt 4B, Albany, NY 12207"). The tool reads an address with
commas by its commas. The state and the ZIP can also be separate parts
("12 Elm St, Troy, NY, 12180"), and "USA" at the end is ignored. For an
address without commas it uses a parser model,
which can put a word of the city into the street.
Keep ZIP codes as text, so that Excel does not remove leading zeros.

## Output columns

**Change the names and order.** In step 4, open *Columns of the output file:
names and order*. Type a new position number to move a column, or type a new
name. Untick *Show in the table* to hide a column in the app's table (it is
still in the files). The app uses your names and order in the table, the CSV,
and the Excel Data sheet, and remembers them for files with the same columns.
*Reset* gives the standard names and order. In the *All rows (table)* tab,
*Show all columns* also shows the columns from your source file.

The tool keeps all your columns and adds these columns:

| Column | Meaning |
|---|---|
| `status` | VALID, FIXED, REVIEW, HOUSE_NOT_FOUND, NO_SUCH_STREET, INCOMPLETE, PO_BOX, OUT_OF_STATE, or EMPTY. After your choices also KEPT or REJECTED |
| `input_address` | Your address on one line, as it is in your file |
| `confidence` | 0 to 1 |
| `std_house`, `std_street`, `std_unit`, `std_city`, `std_state`, `std_zip` | The standardized (corrected) address parts |
| `std_address` | The standardized address on one line |
| `county`, `latitude`, `longitude` | From the reference data |
| `bbl`, `bin` | NYC tax lot and building numbers (only with Geosupport) |
| `source` | The data that made the match |
| `reason` | What the tool changed, or why it did not find a match |
| `option_1` .. `option_3` | The candidates for REVIEW rows |

If one of your input columns has one of these names (for example
`status`), the tool renames your column to `input_<name>` (`input_status`).
The values in it do not change.

## How the tool decides

1. Exact match of house number + street + ZIP → VALID.
2. Exact house + street + city, but a different ZIP → FIXED (ZIP corrected).
3. Similar street name in the same ZIP or city, and the house number exists on that street → FIXED if the match is strong and clearly better than the next match. Otherwise REVIEW.
4. The street is correct, but the house number is one typo from a known number → REVIEW only. The tool never changes a house number automatically.
5. Two real streets with different suffixes ("State St" and "State Ave") → REVIEW only.
6. Numbered streets with different numbers ("W 42 St" and "W 24 St") → never FIXED.
7. The street in your file is a real street, but the house number is only on a
   street with a similar name ("Clinton St" and "Clifton St") → REVIEW only. Your
   address can be correct: the house number can be missing from the data.
8. Different directions ("N Main St" and "S Main St"), different one-letter names
   ("Avenue A" and "Avenue B"), or one more word ("Washington Ave" and
   "Washington Ave Ext") → REVIEW only.
9. The house number and street are only in a different town with a similar ZIP
   code → REVIEW only. The tool corrects a ZIP automatically only if the city agrees.
10. The ZIP in your file has the same street, but not your house number, and the
    house number is on that street in a different ZIP → REVIEW only. Your ZIP can
    be correct, and the house number can be wrong (two digits swapped) or missing
    from the data. The tool corrects a ZIP automatically only if the ZIP in your
    file does not have the street.

A wrong automatic fix is worse than a REVIEW row, so the rules are strict.
On the synthetic test set: 95% of typo rows are fixed automatically, and 0 rows are fixed wrongly.

## How the spell check works

The tool does not use a word dictionary. It compares each address with
the official address data. A street name is "correct" when it is in the
data for that ZIP code or city. The steps below are in the order that
the tool uses them. The code is in `validator/normalize.py`,
`validator/statewide_duckdb.py`, and `validator/classify.py`.

### Step 1: Write both sides in the same format

The tool changes your address and the official addresses to the same
simple format (a "key") before it compares them. Many differences are
format differences, not typos, and this step removes them.

| Rule | Example |
|---|---|
| Upper case, no punctuation | `St. Mark's Pl.` becomes `ST MARKS PL` |
| USPS street suffix abbreviations (Publication 28) | `STREET`, `STR`, `STRT` become `ST`; `AVENUE`, `AV`, `AVENU` become `AVE` |
| Direction abbreviations at the start or the end | `WEST 42 ST` becomes `W 42 ST`; `PARK AVENUE SOUTH` becomes `PARK AVE S` |
| Ordinal numbers | `42ND` becomes `42`; `FIFTH` becomes `5` (FIRST to TWELFTH) |
| Common first words | `SAINT` becomes `ST`, `MOUNT` becomes `MT`, `FORT` becomes `FT` |
| House numbers | Leading zeros removed (`0012` becomes `12`); `37-15` and `12A` stay |
| ZIP codes | First 5 digits; a lost leading zero is added (`6390` becomes `06390`) |
| A letter in a ZIP code | A letter that looks like a digit is read as the digit: `O` as `0`, `I` or `l` as `1`, `S` as `5` (`1220O` becomes `12200`). The `reason` column shows it. A ZIP with a different letter is not used |

### Step 2: Exact match

If the house number, street key, and ZIP are in the data, the address is
VALID. If the house number, street key, and city are in the data with a
different ZIP, the tool corrects the ZIP. It also looks for the same
house number and street in ZIP codes with the same first 3 digits. An area
with the same first 3 digits has many towns, so this result is FIXED only
if the city in your file agrees with it. If the city is different, or
empty, the result is REVIEW.

### Step 2b: Unit text in the street column

The tool moves unit text from the street column to the unit
(`std_unit`), and the `reason` column shows it. The unit is written in
the USPS form: the short unit word, then the number. The tool uses `#`
only when the input does not say what kind of unit it is.

| In the street column | Street | Unit |
|---|---|---|
| `MAIN ST APT 4B`, `MAIN ST #4B`, `MAIN ST SUITE 200` | `MAIN ST` | `APT 4B`, `# 4B`, `STE 200` |
| `MAIN ST 2ND FLOOR`, `MAIN ST LOT 12`, `MAIN ST BLDING 2, APT 3` | `MAIN ST` | `FL 2`, `LOT 12`, `BLDG 2 APT 3` |
| `APT 4B 123 MAIN ST`, `BLDG C 123 MAIN ST` | `123 MAIN ST` | `APT 4B`, `BLDG C` |
| `MAIN ST 4B`, `MAIN ST REAR` (no unit word, or a word that can be a name) | `MAIN ST` | `# 4B`, `REAR` |

Text that is not a unit does not go into the unit:

| In the street column | Result |
|---|---|
| `SUPER 8 4450 EASTERN BLVD` (a name before the house number) | The name is left out. The `reason` column shows it. |
| `E 29TH ST 10016 316` (a ZIP code in the street) | ZIP `10016`, unit `# 316` |
| `E 29TH ST, NEW YOR809` (a city after a comma) | City `NEW YOR`. The numbers are left out. |

The last row is only for a street that is in the data: the tool removes
the last word only if the rest is a real street of the ZIP or city. So
`AVENUE B`, `STATE ROUTE 9`, and `FRONT ST` stay complete. The tool does
not check that the unit exists.

### The corrected address in USPS form

The corrected address follows USPS Publication 28:

| Part | Rule | Example |
|---|---|---|
| Street name | As the reference data writes it. Only the common suffixes and directions are short | `ROCKY GLEN`, `W 42ND ST` |
| City in New York City | The USPS city for the ZIP code, not the borough | `NEW YORK` (Manhattan), `JAMAICA`, `FLUSHING` (Queens) |
| City spelling | The USPS spelling | `LEROY` becomes `LE ROY` |

If the town of the match is not a town that USPS uses for its ZIP code
(for example `POMONA 10931`, USPS: `HILLBURN`), the result is REVIEW
("2 CHECK BEFORE MAILING"). The NYS data can have the town or the ZIP
wrong, so a person must check it.

A NYC PAD record with no ZIP code or with ZIP 10000 (Central Park) is not
a mailing address. The tool does not use it for "1 OK TO MAIL".

### Step 2c: Another spelling of the same street name

If the street key is not a street of the ZIP or city, the tool compares
a second, stronger form of the name with the streets there. Two names
with the same second form are two spellings of one name, so this is
not a guess about a typo. The result is FIXED, and the reason shows
`(another spelling)`.

| Spellings that are the same name | Rule |
|---|---|
| `STATE ROUTE 9`, `NY 9`, `NYS RTE 9`, `ST RT 9`, `STATE HWY 9` | State highway forms |
| `COUNTY ROAD 12`, `COUNTY ROUTE 12`, `CR 12`, `CO RD 12` | County highway forms |
| `US HIGHWAY 20`, `US RT 20`, `US 20` | US highway forms |
| `ROUTE 9`, `RT 9` and a highway 9 of each class | No class in your file. If the area has `STATE ROUTE 9` and `COUNTY ROUTE 9`, the house number decides, or the result is REVIEW |
| `THIRTEENTH ST` and `13 ST`; `FORTY SECOND ST`, `FORTY-SECOND ST` and `42 ST` | Numbers as words, 13 to 99 |
| `MTN VIEW DR` and `MOUNTAIN VIEW DR`; `TPKE RD` and `TURNPIKE RD`; `AVE A` and `AVENUE A` | Short forms in each position of the name |
| `VANBUREN ST` and `VAN BUREN ST`; `MAINST`, `MAINSTREET` and `MAIN ST`; `NORTHMAIN ST` and `N MAIN ST` | The same letters with or without spaces |
| `MAIN ST N`, `NO MAIN ST` and `N MAIN ST` | Position and form of the direction |
| `MLK BLVD`, `DR MARTIN LUTHER KING JR BLVD` and `MARTIN LUTHER KING BLVD` | `MLK`, the title `DR`, and `JR` |

A state highway is never read as a county highway with the same
number, and `STATE ROUTE 9` is never `STATE ROUTE 9N`. This check does
not change the keys in the database, so a new build of the reference
data is not necessary.

### Step 3: Typos in the street name (similarity score)

The tool compares your street key with each street in the same ZIP code
or city. It does not compare with streets in other areas. For each pair
it calculates a score from 0 to 1. The score is the larger of these two
measures (library: `rapidfuzz`):

- **Jaro-Winkler similarity.** It counts the letters that the two names
  share in almost the same position, and it lowers the score for letters
  in a different order. It gives extra weight to names that start with
  the same letters, because typos are less frequent at the start of a
  word. This measure finds a missing letter, an extra letter, a wrong
  letter, and two letters in the wrong order (`STAET` and `STATE`).
- **Token sort ratio.** It puts the words of each name in alphabetical
  order and then compares the two texts. This measure finds words in a
  different order (`MAIN ST N` and `N MAIN ST`).

Then the tool applies three rules to the score:

| Situation | Rule | Reason |
|---|---|---|
| Your street has no suffix (`MAIN` and `MAIN ST`) | Score is at least 0.96 | It is safe to add a missing suffix |
| The two suffixes are different (`STATE ST` and `STATE AVE`) | Score is at most 0.90 | These are usually two real streets |
| The numbers are different (`W 42 ST` and `W 24 ST`) | Score is at most 0.85 | These are two different streets |

A street is a candidate only if its score is 0.80 or more **and** your
house number is on that street in the data. The house number check
removes most streets that only look similar.

Some differences are small as text, but they are usually two different
real streets. For these, the score does not decide. The candidate is
always REVIEW, and the `reason` column starts with the cause:

| Situation | Example | Reason starts with |
|---|---|---|
| The street in your file is a real street in that ZIP or city, and the house number is on a similar street | `CLINTON ST` and `CLIFTON ST` | the typed street exists but this house number is on a similar street |
| Different directions | `N MAIN ST` and `S MAIN ST` | the direction is different |
| Different one-letter names | `AVENUE A` and `AVENUE B` | a one-letter part of the street name is different |
| One more whole word | `WASHINGTON AVE` and `WASHINGTON AVE EXT` | the street names differ by a whole word |
| A direction is added or removed, and the area has two streets with that name | `MAIN ST`, where `N MAIN ST` and `S MAIN ST` exist | more than one street has this name with a direction |

In these cases your address can be correct, and the house number can
be missing from the data. The tool shows the similar address as an
option, and you can keep your address ("Keep as entered"). In the
**Bulk choices** tab, these rows are in the group "Another real street
or town".

A missing direction is added automatically only if the area has one
street with that name (`MADISON ST` becomes `N MADISON ST` when there is
no other Madison Street). A missing street type is added automatically
(`MAIN` becomes `MAIN ST`).

### Step 4: Typos in the city, the ZIP, and the house number

- **City.** If the city is not in the data, the tool uses the closest
  known city name with a Jaro-Winkler score of 0.90 or more (`BROOKLN`
  becomes `BROOKLYN`). This lowers the score of the address by 0.02.
- **ZIP.** A ZIP that is different from the ZIP in the data lowers the
  score by 0.02. The tool shows the change in the `reason` column.
- **House number.** If the street is correct (score 0.95 or more) but the
  house number is not on it, the tool looks for known house numbers on
  that street that are one typo away: one digit added, removed, or
  changed (Levenshtein distance 1), or two digits in the wrong order
  (`1243` and `1234`). These are always REVIEW. The tool never changes a
  house number automatically. The options are in the order of the most
  usual typing errors: two digits next to each other swapped, two other
  digits swapped, one digit wrong, one digit missing or added. House
  numbers in your ZIP come before house numbers in a different ZIP of
  the city. If the same house number is at a different place (a similar
  street, a different ZIP, a different town), that address is one of the
  3 options too.

### Step 5: Street names that sound the same

If no street has a similar spelling, the tool looks for a street that
sounds the same (library: `jellyfish`, Metaphone codes). Metaphone
changes each word to a short code for its sound in English, so
`KATHERINE` and `CATHERINE` get the same code. The tool makes the code
from the street name without its suffix. Numbers stay as they are. A
sound-alike match has a score of 0.85, so it is always REVIEW
(`LUCAUT LN` for `LOOKOUT LN`).

### Step 6: NYC street names (PAD)

In New York City, the PAD Street Name Dictionary gives all the official
names of a street. The tool accepts an alias in its own borough
(`6 AVENUE` is `AVENUE OF THE AMERICAS`). It uses the same similarity
score as in step 3 for typos in NYC street names, and a candidate needs
a PAD house-number range that contains the house number.

### Step 7: FIXED or REVIEW

The tool puts the candidates in order of score and then decides:

| Result | Condition |
|---|---|
| FIXED | The best score is 0.92 or more, **and** it is at least 0.04 higher than the next candidate, **and** the house number did not change, **and** none of the REVIEW-only situations in steps 2 and 3 applies |
| REVIEW | A candidate has a score of 0.80 or more, but one of the conditions for FIXED is not true. The tool shows up to 3 options |
| Not found | No candidate has a score of 0.80 or more |

The `reason` column shows each change (for example
`street 'STAET STREET' -> 'STATE STREET'` or `ZIP 10063 -> 10036`), and the
`confidence` column shows the score.

### What the spell check does not do (known limits)

The script `scripts/phase0_probes.py` measures these items on the real
data. Work on them is in progress.

- It does not check that an apartment or unit number exists.
- If the street in your file is not in your ZIP or city, and a street
  with a similar name is ("HILL LN" and "HILLTOP LN"), the tool can change
  it automatically. The street in your file can be a real street in a
  different town.
- PO boxes ("PO BOX 12") have the status PO_BOX, and addresses in another
  state have the status OUT_OF_STATE (still deliverable, mailed as written).
  The tool does not check them. Rural
  routes ("RR 2 BOX 5") have the status INCOMPLETE.
- A fraction in the house number ("123 1/2 MAIN ST") and a house number
  without a space ("123MAIN ST") are not read correctly from the street column.

### Measured results (14 December 2026)

Measured with `scripts/phase0_probes.py` on the NYS Address Points
(5,623,311 addresses) and PAD 26C. "Before" is the tool without the
REVIEW-only rules 7 to 9 in "How the tool decides". "After" is the tool
with these rules.

| Test | Before | After |
|---|---|---|
| Look-alike streets: changed to the other street automatically | 321 of 344 | 0 of 344 |
| Other town with a similar ZIP code: moved automatically | 100 of 100 | 0 of 100 |
| A letter in the ZIP code: read as a different ZIP | 100 of 100 | 0 of 100 |
| Ordinary errors, 1,633 real addresses with one error: correct | 1,395 | 1,383 |
| Ordinary errors: correct, but the unit was lost | 17 | 0 |
| Ordinary errors: wrong address | 5 | 1 |
| Ordinary errors: REVIEW | 208 | 241 |
| Ordinary errors: not found | 8 | 8 |

The one wrong address after the rules is a record of the reference data
with unit text in its street name ("CAMPING LOOP ROAD SITE A10"). The
tool matched it to "CAMPING LOOP ROAD" at the same house number and ZIP.

Large test with the rules (**Run Large Accuracy Test.command**, 47,621 real
addresses with one error, 17 kinds of error):

| Result | Rows |
|---|---|
| Correct (VALID or FIXED) | 40,489 |
| Wrong address | 5 |
| REVIEW, the right answer is option 1 | 5,494 |
| REVIEW, the right answer is option 2 or 3 | 970 |
| REVIEW, the right answer is not an option | 467 |
| Not found | 196 |

The wrong-fix rate is 5 of 40,494 automatic results (1.2 in 10,000; the
upper limit of the 95% interval is 2.9 in 10,000). All 5 are in one kind
of error: two digits of the house number swapped. For the 16 other kinds
of error together, there are 0 wrong results in 40,489 automatic results.
**Show Wrong Rows.command** lists the wrong rows without house numbers.

In all 5 rows, the street is one street in two ZIP codes of one city,
and the swapped house number exists in the other ZIP. The tool read
this as a wrong ZIP. Rule 10 in "How the tool decides" is for this case.

Large test with steps 2b and 2c and a first form of rule 10 (the same
47,621 addresses):

| Result | Before | After |
|---|---|---|
| Correct (VALID or FIXED) | 40,489 | 42,584 |
| Wrong address | 5 | 2 |
| REVIEW | 6,931 | 4,888 |
| Not found | 196 | 147 |
| Unit text in the street column: correct | 1,484 of 3,000 | 3,000 of 3,000 |
| A space removed: correct | 2,390 of 3,000 | 2,981 of 3,000 |

The first form of rule 10 corrected the ZIP if the house number was
outside the house numbers of the ZIP in the file. The 2 wrong rows are
this case ("561 CRESCENT AVENUE, BUFFALO 14214" typed as 651: the house
651 is in 14216). Rule 10 is now as written above.

Large test with rule 10 as written above, the new order of the REVIEW
options and one-line addresses read by their commas (48,479 addresses:
the same 47,621, and 858 of two new kinds of error):

| Result | Count |
|---|---|
| Correct (VALID or FIXED) | 43,427 |
| Wrong address | 1 |
| REVIEW, the right answer is option 1 | 4,791 |
| REVIEW, the right answer is option 2 or 3 | 105 |
| REVIEW, the right answer is not an option | 11 |
| Not found | 144 |

The 1 wrong row is a test address that is real: house 440 was typed as
404, and 404 is an address in NYC PAD, so VALID is the correct result.
Without that row there are 0 wrong results in 43,427. The upper limit of
the 95% interval is about 0.9 in 10,000, which supports the target of 1
in 10,000 for these kinds of error.

- A swapped house number (3,000 rows): the right number is option 1 in
  2,964 rows and option 2 or 3 in 35. Before, it was not an option in 437.
- Cost of rule 10: 49 rows with a wrong ZIP are now REVIEW, because the
  wrong ZIP has the same street.
- One-line addresses without an error: 3,000 of 3,000 are VALID
  (before: 2,989).

Known limit, from probe D: if a house number is not in the data and the
street name has a typing error, the tool can choose a similar street that
has the number. This occurred in 7 of 3,000 such test addresses
("13 SHERIDNA AVENUE": Sheridan Avenue does not have house 13, Sherman
Avenue has it, and the tool chose Sherman Avenue). If only the house
number is not in the data, 0 of 3,000 were wrong. A rule for this case is
the next change.

## NYC PAD (strongly recommended for NYC addresses)

The public NYS Address Points file has almost no addresses in the five
boroughs of New York City. For NYC addresses, the tool uses PAD
(Property Address Directory), the free NYC Planning address file that
Geosupport uses. It needs no installer. With PAD, the tool:

- Accepts a NYC address if the house number is inside a PAD house-number
  range on the same street and the same side of the street. The `source`
  column shows "NYC PAD".
- Accepts NYC street-name aliases from the PAD Street Name Dictionary.
  For example, "6 AVENUE" is AVENUE OF THE AMERICAS, and "CENTER ST" is
  CENTRE STREET. The tool uses an alias only in its own borough.
- Fixes typos in NYC street names, for example "EASTRN PKWY" becomes
  EASTERN PARKWAY (status FIXED). It does this only if the house number
  is in a PAD range on that street, and the match is clearly the best one.
- Never changes a NYC ZIP code automatically. The same street name can be
  two different streets ("EAST 5 STREET" is in Manhattan and in
  Brooklyn), so a ZIP change is always REVIEW.
- Adds the BBL (tax lot) and BIN (building number) to NYC rows.

To add PAD:

1. Do the steps in "Setup" first.
2. In a browser, go to NYC Planning's PAD download page
   (https://www.nyc.gov/content/planning/pages/resources/datasets/pad)
   and download the PAD zip file (Property Address Directory). NYC Open
   Data has the same file: https://data.cityofnewyork.us/download/bc8t-ecyu/application/zip
3. Unzip it. Keep **bobaadr.txt** and the **snd*.txt** file (for example
   snd26Ccow.txt) in the same folder. Double-click **Add NYC PAD.command**.
   Drag **bobaadr.txt** into the Terminal window, then press Return. The
   loader finds the snd file in the same folder.
4. Start the validator again. The sidebar shows the PAD file and its date.

PAD has a new release about each quarter. Each time, do steps 2 to 4 again.

**Note:** The PAD loader reads the header row of `bobaadr.txt`. It
needs these columns: `boro`, `lhnd`, `hhnd`, `stname`, `zipcode`, and
`b10sc` (or `scboro` and `sc5`). It uses `block`, `lot`, and `bin` if
they are in the file. If a column is missing, the loader stops and
shows all the column names. Tested on PAD release 26C (December 2026):
1,325,025 address rows and 121,069 street names.

## NYC Geosupport (not available on Mac)

NYC Planning's Geosupport Desktop Edition is for Windows and Linux only.
The Mac version uses NYC PAD for NYC addresses (see above). PAD gives the
street-name aliases, BBL, and BIN.

## For developers

The tests run on GitHub Actions on macOS (Python 3.10 and 3.12) at each
push to `main` and each pull request (`.github/workflows/tests.yml`). The
accuracy tests run two times: without and with the PAD tables. A second
job runs the three `.command` launchers on macOS, and checks that the
page starts.

The workflow `.github/workflows/portable-zip.yml` builds the portable ZIP
(`portable/build_zip.py`), tests it on an Apple silicon and an Intel Mac
(`portable/smoke_test.py`), and puts it on the `mac-portable` release at
each push to `main`. The bundled Python comes from the
python-build-standalone project. To use a newer Python, change
`PBS_RELEASE` and `PYTHON_VERSION` in `portable/build_zip.py`.

```
pip install -r requirements.txt
python sample/make_sample.py
python scripts/build_reference.py sample/sample_reference.csv --out data/sample.duckdb
python scripts/build_pad.py sample/sample_pad_bobaadr.txt --db data/sample.duckdb
python -m pytest -q
streamlit run app.py
```

Project layout:

```
*.command                    Mac launchers (double-click in Finder)
scripts/mac_common.sh        Shared steps for the Mac launchers
portable/launcher.py         Portable version: setup page and launcher (standard library only)
portable/setup.html          Portable version: the setup page
portable/build_zip.py        Builds the portable ZIP
app.py                       Streamlit page
validator/normalize.py       Parse and normalize addresses (USPS abbreviations)
validator/router.py          NYC borough or not
validator/statewide_duckdb.py  Exact and fuzzy match against DuckDB
validator/nyc_pad.py         NYC PAD aliases and house-number ranges
validator/usps.py            USPS tables: NYC city names, city spellings
validator/nyc_geosupport.py  Optional Geosupport path
validator/classify.py        Scores -> status rules
validator/pipeline.py        Column mapping and output table
scripts/build_reference.py   Builds the DuckDB file from the NYS file
scripts/build_pad.py         Adds the NYC PAD file to the DuckDB file
scripts/phase0_probes.py     Checks the audit findings against the reference data (changes nothing)
sample/                      Synthetic sample data (not real records)
tests/                       Unit tests and the accuracy test
```

## Phase 0 probes (accuracy work)

Double-click **Run Phase 0 Probes.command** (or run `python scripts/phase0_probes.py`).
**Run Large Accuracy Test.command** runs the same probes with 3,000 test addresses
for each kind of ordinary error (about 20 minutes on the full NYS data).
**Show Wrong Rows.command** lists the rows with a wrong address from the last run,
without house numbers. It takes a few seconds.
The script changes nothing. It makes test addresses from the reference
data, runs them through the validator, and writes `phase0_output/phase0_report.html`.
The report has street names, cities, and ZIP codes, and no house numbers.
The file `phase0_details.csv` has the full test addresses. Keep it local.

The probes check these cases:

- A look-alike street has the house number, and the typed street is real
  ("Clinton St" and "Clifton St", "N Main St" and "S Main St").
- The house number is only in a different town with the same first 3 ZIP digits.
- A letter in the ZIP code ("1220O").
- Two spellings of the same street that get different keys ("RT 9" and "STATE ROUTE 9").
- Ordinary errors on real addresses, where the right answer is known (typing
  errors in the street name, a missing street type, a wrong ZIP, a city typo,
  unit text in the street column, one-line input). This is the baseline: how
  many the tool corrects, sends to REVIEW, or gets wrong.

## Planned next steps

- Test the PAD loader with the current PAD release.
- Test with the real NYS file. Check the coverage in the counties that you use.
