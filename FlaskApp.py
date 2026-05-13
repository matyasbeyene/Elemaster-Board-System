from flask import Flask, render_template, request, redirect, url_for, session, send_file
import mysql.connector
import io
import barcode
import string
from flask import jsonify
import pandas as pd
from barcode.writer import ImageWriter
from datetime import datetime , timedelta
from collections import defaultdict
from itertools import accumulate
import sys
import re
import pandas as pd
import os
import re
import subprocess


base_dir = os.path.dirname(os.path.abspath(__file__))

# Construct platform-independent file paths
excel_file = os.path.join(base_dir, 'SFC1.xlsx')
csv_file = os.path.join(base_dir, 'SFC1.csv')
if not os.path.exists(csv_file) or os.path.getmtime(excel_file) > os.path.getmtime(csv_file):
    df = pd.read_excel(excel_file)
    df.to_csv(csv_file, index=False)

# Load the CSV (faster read)
df = pd.read_csv(csv_file)

app = Flask(__name__)
app.secret_key = 'Brother7860dw.'  # Needed for session

db_config = {
    'host': 'localhost', #10.20.55.11
    'user': 'root',
    'password': 'Brother7860dw.',
    'database': 'tesintg'
}
def get_db():
    return mysql.connector.connect(**db_config)


db = mysql.connector.connect(**db_config)
cursor = db.cursor(dictionary=True)




@app.route('/generate_barcode/<text>')
def generate_barcode(text):

    CODE128 = barcode.get_barcode_class('code128')
    buffer = io.BytesIO()
    barcode_obj = CODE128(text, writer=ImageWriter())
    barcode_obj.write(buffer)
    buffer.seek(0)
    return send_file(buffer, mimetype='image/png')

def log_to_database(board_id, status, station, signature, test, unique_identifier):
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")

        # Determine Active value
        active = 1 if int(status) >= 1 else 0

        # Get most recent WIP value for this board_id
        cursor.execute("""
            SELECT WIP FROM testing_table 
            WHERE Board_ID = %s 
            ORDER BY time DESC 
            LIMIT 1
        """, (board_id,))
        last_wip = cursor.fetchone()
        wip = last_wip[0] if last_wip else 0

        # If unique_identifier is None, try to fetch from the most recent log
        if unique_identifier is None:
            cursor.execute("""
                SELECT Unique_Identifier FROM testing_table
                WHERE Board_ID = %s
                ORDER BY time DESC
                LIMIT 1
            """, (board_id,))
            uid_result = cursor.fetchone()
            unique_identifier = uid_result[0] if uid_result else None

        # Insert new log
        sql = """
            INSERT INTO testing_table (Board_ID, Status, station, signature, time, Test, Active, WIP, Unique_Identifier)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        values = (board_id, status, station, signature, timestamp, test, active, wip, unique_identifier)

        cursor.execute(sql, values)
        conn.commit()
        cursor.close()
        conn.close()
        print("Insert successful")  # Debug
    except Exception as e:
        print("Database error in log_to_database:", e)
        raise

@app.route('/logging_board_id', methods=['GET', 'POST'])
def logging_board_id():
    if request.method == 'POST':
        board_id = request.form.get('board_id')

        if not board_id:
            error = "Please enter a Board ID."
            return render_template('logging_board_id.html', error=error)

        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        # Get the most recent log for the Board_ID
        cursor.execute("""
            SELECT Unique_Identifier, WIP 
            FROM testing_table
            WHERE Board_ID = %s
            ORDER BY time DESC
            LIMIT 1
        """, (board_id,))
        last_log = cursor.fetchone()

        conn.close()

        # Check if there’s no log or the Unique_Identifier is missing
        if not last_log or not last_log["Unique_Identifier"]:
            error = "This board has no Unique Identifier. Please register or assign it first."
            return render_template('logging_board_id.html', error=error)

        # Optional: You can also check WIP here if still needed
        unique_id = last_log["Unique_Identifier"]

        # Reconnect to get the latest log for this unique identifier
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT WIP 
            FROM testing_table
            WHERE Unique_Identifier = %s
            ORDER BY time DESC
            LIMIT 1
        """, (unique_id,))
        latest_log = cursor.fetchone()
        conn.close()

        if latest_log and latest_log["WIP"] == 1:
            error = "This serial number is either from a completed PCA or should be in shipment. Try another serial number."
            return render_template('logging_board_id.html', error=error)

        # If everything is good, move to next step
        session['board_id'] = board_id
        return redirect(url_for('logging_signature'))


    return render_template('logging_board_id.html')

@app.route('/logging/signature', methods=['GET', 'POST'])
def logging_signature():
    if request.method == 'POST':
        session['signature'] = request.form['signature']
        return redirect(url_for('logging_station'))
    return render_template('logging_signature.html')

@app.route('/logging/station', methods=['GET', 'POST'])
def logging_station():
    if request.method == 'POST':
        session['station'] = request.form['station']
        return redirect(url_for('logging_test'))
    return render_template('logging_station.html')

@app.route('/logging/test', methods=['GET', 'POST'])
def logging_test():
    if request.method == 'POST':
        test = request.form.get('test')
        session['test'] = test
        return redirect(url_for('logging_status'))
    return render_template('logging_test.html')

@app.route('/logging/status', methods=['GET', 'POST'])
def logging_status():
    if request.method == 'POST':
        status = request.form.get('status')
        print('Received status:', status)

        if not status or not status.isdigit() or not (0 <= int(status) <= 9):
            print('Validation failed for status')
            return render_template('logging_status.html', error="Enter a number 0–9.")

        session['status'] = int(status)

        board_id = session.get('board_id')
        signature = session.get('signature')
        station = session.get('station')
        test = session.get('test')

        # ✅ Fetch last Unique_Identifier for this board_id
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT Unique_Identifier
            FROM testing_table
            WHERE Board_ID = %s
            ORDER BY time DESC
            LIMIT 1
        """, (board_id,))
        result = cursor.fetchone()
        cursor.close()
        conn.close()

        unique_identifier = result["Unique_Identifier"] if result and result["Unique_Identifier"] else None

        print(f'Logging: board_id={board_id}, status={status}, station={station}, signature={signature}, test={test}, UID={unique_identifier}')

        try:
            log_to_database(board_id, session['status'], station, signature, test, unique_identifier)
            print('Logged to database successfully')
        except Exception as e:
            print('Error logging to database:', e)
            return render_template('logging_status.html', error="Database error.")

        session.clear()
        return redirect(url_for('logging_board_id'))

    return render_template('logging_status.html')

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/retrieve', methods=['GET'])
def retrieve_data():
    change_path = os.path.join(os.path.dirname(__file__), 'SFC1.xlsx')
    df = pd.read_excel(change_path)

    csv_path = os.path.join(os.path.dirname(__file__), 'SFC1.csv')
    df.to_csv(csv_path, index=False)


    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    # Step 1: Get rows with NULL EPU or NULL HPU (to also update HPU)
    cursor.execute("SELECT ID, Board_ID FROM testing_table WHERE EPU IS NULL OR HPU IS NULL")
    null_rows = cursor.fetchall()

    if null_rows:
        excel_path = os.path.join(os.path.dirname(__file__), 'SFC1.csv')
        df = pd.read_csv(excel_path)
        df['Work Order'] = df.iloc[:, 4].astype(str).str.zfill(8)  # Column E
        df['Part Number'] = df.iloc[:, 6]  # Column G (EPU)
        df['Hitachi Part Number'] = df.iloc[:, 56]  # Column BE (0-based index 56)

        update_data = []
        for row in null_rows:
            board_id = row['Board_ID']
            match_letters = re.match(r'^([A-Za-z]+)?0*(\d+)', board_id)
            if match_letters:
                prefix = match_letters.group(1) or ''
                numbers = match_letters.group(2)
                if len(numbers) > 4:
                    numbers = numbers[:-4]  # Remove last 4 digits
                work_order_filtered = f'{prefix}{numbers}'
            else:
                work_order_filtered = ''  # fallback if pattern fails

            padded_work_order = work_order_filtered.zfill(9)  # ensures match with '00000####' format
            # --- End of updated work_order filter logic ---

            match = df[df['Work Order'].astype(str).str.replace(r'^0+(?=\d)', '', regex=True) == padded_work_order]
            if not match.empty:
                # EPU value
                part_number = match.iloc[0]['Part Number']
                if pd.isna(part_number):
                    part_number = None
                else:
                    part_number = str(part_number)

                # HPU value
                hitachi_part = match.iloc[0]['Hitachi Part Number']
                if pd.isna(hitachi_part):
                    hitachi_part = None
                else:
                    hitachi_part = str(hitachi_part)

                # Append tuple for update
                update_data.append((part_number, hitachi_part, row['ID']))

        # Perform updates for each row (update both EPU and HPU)
        if update_data:
            update_query = "UPDATE testing_table SET EPU = %s, HPU = %s WHERE ID = %s"
            cursor.executemany(update_query, update_data)
            conn.commit()
    # Input filters
    part_number_filter = request.args.get('part_number')
    unique_toggle = request.args.get('unique')
    board_id = request.args.get('board_id')
    station = request.args.get('station')
    test = request.args.get('test')
    status = request.args.get('status')
    signature = request.args.get('signature')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    work_order = request.args.get('work_order')
    Active = request.args.get('Active')
    WIP = request.args.get('WIP')
    Unique_Identifier = request.args.get('Unique_Identifier')
    hpu_filter = request.args.get('hpu')  # New filter
    filter_active_incoming = request.args.get('filter_active_incoming')
    filter_active_bonepile = request.args.get('filter_active_bonepile')
    filter_bonepile = request.args.get('filter_bonepile')
    filter_inwip = request.args.get('filter_inwip')
    filter_outwip = request.args.get('filter_outwip')
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    query = "SELECT * FROM testing_table"
    filters = []
    params = []

    # LIKE filters
    if board_id:
        filters.append("Board_ID LIKE %s")
        params.append(f"%{board_id}%")
    if station:
        filters.append("station LIKE %s")
        params.append(f"%{station}%")
    if test:
        filters.append("Test LIKE %s")
        params.append(f"%{test}%")
    if status:
        filters.append("Status LIKE %s")
        params.append(f"%{status}%")
    if signature:
        filters.append("signature LIKE %s")
        params.append(f"%{signature}%")
    if work_order:
        filters.append("Board_ID LIKE %s")
        params.append(f"%{work_order}%")
    if Active:
        filters.append("Active = %s")
        params.append(Active)
    if WIP:
        filters.append("WIP = %s")
        params.append(WIP)
    if Unique_Identifier:
        filters.append("Unique_Identifier LIKE %s")
        params.append(f"%{Unique_Identifier}%")
    if start_date and end_date:
        filters.append("DATE(Time) BETWEEN %s AND %s")
        params.extend([start_date, end_date])

    if filters:
        query += " WHERE " + " AND ".join(filters)

    query += " ORDER BY ID ASC"

    cursor.execute(query, params)
    rows = cursor.fetchall()
    # Status row filter (latest per UID)
    if filter_active_incoming or filter_active_bonepile or filter_bonepile or filter_inwip or filter_outwip or unique_toggle:
        uid_latest = {}
        for row in rows:
            uid = row['Unique_Identifier']
            if uid not in uid_latest or row['ID'] > uid_latest[uid]['ID']:
                uid_latest[uid] = row
        status_rows = list(uid_latest.values())

        # WIP filters first
        if filter_inwip:
            status_rows = [r for r in status_rows if r['WIP'] == 0]
        if filter_outwip:
            status_rows = [r for r in status_rows if r['WIP'] == 1]

        # Then Active filters
        if filter_active_incoming:
            status_rows = [r for r in status_rows if r['Active'] == 0 and r['WIP'] == 0 and r['Test']== 'Incoming']
        if filter_active_bonepile:
            status_rows = [r for r in status_rows if r['Active'] == 0 and r['WIP'] == 0 and r['Test'] == 'Bonepile Active']
        if filter_bonepile:
            status_rows = [r for r in status_rows if r['Active'] == 1 and r['WIP'] == 0]

        rows = status_rows

    # Final filter: one of each toggle
    if unique_toggle:
        latest = {}
        for r in rows:
            uid = r['Unique_Identifier']
            if uid not in latest or r['ID'] > latest[uid]['ID']:
                latest[uid] = r
        rows = list(latest.values())

    # Filter rows if part_number filter is applied
    data = []
    for r in rows:
        if part_number_filter and part_number_filter.lower() not in str(r.get('EPU', '')).lower():
            continue
        if hpu_filter and hpu_filter.lower() not in str(r.get('HPU', '')).lower():
            continue
        data.append(r)


    headers = list(rows[0].keys()) if rows else []

    cursor.close()
    conn.close()

    return render_template('retrieve.html', data=data, headers=headers + ['Part Number', 'HPU'], row_count=len(data))


@app.route('/backup_sql', methods=['GET'])
def backup_sql():
    # Output .sql file path
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_file = os.path.join(base_dir, f'sql_backup_{timestamp}.sql')

    # Command to dump the database using mysqldump
    command = [
        r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe",
        '-h', db_config['host'],
        '-u', db_config['user'],
        f"-p{db_config['password']}",
        db_config['database']
    ]

    try:
        with open(backup_file, 'w') as f:
            subprocess.run(command, stdout=f, check=True)

        return send_file(backup_file, as_attachment=True)

    except subprocess.CalledProcessError as e:
        return f"Error during SQL backup: {e}", 500





@app.route('/download_excel', methods=['GET'])
def download_excel():
    # Build base query
    query = "SELECT * FROM testing_table"
    filters = []
    params = []

    # Input filters
    board_id = request.args.get('board_id')
    status = request.args.get('status')
    station = request.args.get('station')
    test = request.args.get('test')
    signature = request.args.get('signature')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    part_number_filter = request.args.get('part_number')
    work_order = request.args.get('work_order')
    Active = request.args.get('Active')
    WIP = request.args.get('WIP')
    Unique_Identifier = request.args.get('Unique_Identifier')
    hpu_filter = request.args.get('hpu')
    unique_toggle = request.args.get('unique')
    
    filter_active_incoming = request.args.get('filter_active_incoming')
    filter_active_bonepile = request.args.get('filter_active_bonepile')
    filter_bonepile = request.args.get('filter_bonepile')
    filter_inwip = request.args.get('filter_inwip')
    filter_outwip = request.args.get('filter_outwip')

    # Apply filters
    if board_id:
        filters.append("Board_ID LIKE %s")
        params.append(f"%{board_id}%")
    if station:
        filters.append("station LIKE %s")
        params.append(f"%{station}%")
    if test:
        filters.append("Test LIKE %s")
        params.append(f"%{test}%")
    if status:
        filters.append("Status LIKE %s")
        params.append(f"%{status}%")
    if signature:
        filters.append("signature LIKE %s")
        params.append(f"%{signature}%")
    if start_date and end_date:
        filters.append("DATE(Time) BETWEEN %s AND %s")
        params.extend([start_date, end_date])
    if work_order:
        filters.append("Board_ID LIKE %s")
        params.append(f"%{work_order}%")
    if Active:
        filters.append("Active = %s")
        params.append(Active)
    if WIP:
        filters.append("WIP = %s")
        params.append(WIP)
    if Unique_Identifier:
        filters.append("Unique_Identifier = %s")
        params.append(Unique_Identifier)

    if filters:
        query += " WHERE " + " AND ".join(filters)

    query += " ORDER BY ID ASC"

    # Execute query
    conn = mysql.connector.connect(**db_config)
    df = pd.read_sql(query, conn, params=params)
    conn.close()

    # Apply UID "latest only" logic
    if unique_toggle or filter_active_incoming or filter_active_bonepile or filter_bonepile or filter_inwip or filter_outwip:
        df = df.sort_values('ID')
        df = df.groupby('Unique_Identifier', as_index=False).last()

        # Status-based filtering
        if filter_inwip:
            df = df[df['WIP'] == 0]
        if filter_outwip:
            df = df[df['WIP'] == 1]
        if filter_active_incoming:
            df = df[(df['Active'] == 0) & (df['WIP'] == 0) & (df['Test'].str.lower() == 'Incoming')]
        if filter_active_bonepile:
            df = df[(df['Active'] == 0) & (df['WIP'] == 0) & (df['Test'].str.lower() == 'active bonepile')]
        if filter_bonepile:
            df = df[(df['Active'] == 1) & (df['WIP'] == 0)]

   # Rename columns if necessary
    if 'Part Number' not in df.columns and 'Part_Number' in df.columns:
        df.rename(columns={'Part_Number': 'Part Number'}, inplace=True)

    if 'Hitachi Part Number' not in df.columns and 'Hitachi_Part_Number' in df.columns:
        df.rename(columns={'Hitachi_Part_Number': 'HPU'}, inplace=True)
    else:
        df.rename(columns={'Hitachi Part Number': 'HPU'}, inplace=True)

    if part_number_filter:
        df = df[df['Part Number'].astype(str).str.contains(part_number_filter, na=False)]
    if hpu_filter:
        df = df[df['HPU'].astype(str).str.contains(hpu_filter, na=False)]


   

    # Return as Excel
    output = io.BytesIO()
    df.to_excel(output, index=False)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name='filtered_data.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

def generate_unique_identifier(cursor):
    cursor.execute("""
        SELECT Unique_Identifier FROM testing_table
        WHERE Unique_Identifier LIKE 'A%'
    """)
    results = cursor.fetchall()

def generate_unique_identifier(cursor):
    cursor.execute("""
        SELECT Unique_Identifier FROM testing_table
        WHERE Unique_Identifier LIKE 'A%'
    """)
    results = cursor.fetchall()

    max_num = 0
    for row in results:
        uid = row[0]
        if uid and len(uid) == 7 and uid.startswith('A'):
            try:
                num = int(uid[1:])  # extract number part, e.g., '010000'
                if num > max_num:
                    max_num = num
            except ValueError:
                continue

    new_num = max_num + 1
    return f"A{new_num:06d}"  # Pad with zeros to keep format like A010001

@app.route('/active_register', methods=['GET', 'POST'])
def active_register():
    if 'location_code' not in session:
        session['location_code'] = ''
    if 'location_letter' not in session:
        session['location_letter'] = ''
    if 'bonepile_state' not in session:
        session['bonepile_state'] = '0'
    if 'scanned_boards' not in session:
        session['scanned_boards'] = []

    last_logged = None
    error = None

    if request.method == 'POST':
        action = request.form.get('action')
        board_id = request.form.get('board_id')
        bonepile_hidden = request.form.get('bonepile_hidden', '0')

        session['bonepile_state'] = bonepile_hidden
        input_code = request.form.get('location_code', '').strip()
        input_letter = request.form.get('location_letter', '').strip()

        if input_code:
            session['location_code'] = input_code
        if input_letter:
            session['location_letter'] = input_letter
        session.modified = True

        if action == 'clear':
            session['scanned_boards'] = []
            last_logged = "Board scan list cleared."

        elif action == 'add' and board_id and re.match("^[A-Za-z0-9]+$", board_id):
            session['scanned_boards'].append(board_id)
            session.modified = True

        elif action == 'finish' and session['scanned_boards']:
            try:
                conn = mysql.connector.connect(**db_config)
                cursor = conn.cursor()

                scanned = session['scanned_boards']
                format_strings = ','.join(['%s'] * len(scanned))
                cursor.execute(f"SELECT Board_ID FROM testing_table WHERE Board_ID IN ({format_strings})", scanned)
                existing_boards = set(row[0] for row in cursor.fetchall())

                duplicates = [bid for bid in scanned if bid in existing_boards]

                if duplicates:
                    rework_returns = []
                    non_registerable = []

                    for bid in duplicates:
                        cursor.execute("""
                            SELECT Unique_Identifier FROM testing_table 
                            WHERE Board_ID = %s ORDER BY Time DESC LIMIT 1
                        """, (bid,))
                        result = cursor.fetchone()
                        if not result:
                            non_registerable.append(bid)
                            continue

                        uid = result[0]
                        cursor.execute("""
                            SELECT Board_ID, Station, Test, Status, Signature, Time, WIP, Active, Unique_Identifier
                            FROM testing_table WHERE Unique_Identifier = %s ORDER BY Time
                        """, (uid,))
                        logs = cursor.fetchall()

                        last_wip_0_idx = -1
                        for i, row in enumerate(logs):
                            if row[6] == 0:  # WIP = 0
                                last_wip_0_idx = i

                        if last_wip_0_idx == -1 or last_wip_0_idx + 1 >= len(logs):
                            non_registerable.append(bid)
                            continue

                        next_row = logs[last_wip_0_idx + 1]
                        if next_row[2].lower() == 'rework':
                            rework_returns.append((bid, uid, next_row[4]))  # Board_ID, UID, Signature
                        else:
                            non_registerable.append(bid)

                    if non_registerable:
                        error = f"The following Serial Numbers are already in WIP or completed: {', '.join(non_registerable)}"
                    else:
                        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                        for bid, uid, sig in rework_returns:
                            cursor.execute("""
                                INSERT INTO testing_table 
                                (Board_ID, Station, Test, Status, Signature, Time, WIP, Active, Unique_Identifier)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """, (
                                bid, 'Register', 'Rework Return', 0, session['location_code'] + session['location_letter'], now, 0, 0, uid
                            ))

                        conn.commit()
                        last_logged = f"Rework return boards logged: {', '.join(bid for bid, _, _ in rework_returns)}"

                else:
                    # Fresh registration
                    uid = generate_unique_identifier(cursor)
                    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    signature = session['location_code'] + session['location_letter']
                    station = 'Register'
                    test = "Bonepile" if session['bonepile_state'] == '1' else "Incoming"
                    status = 0
                    wip = 0
                    active = 1 if session['bonepile_state'] == '1' else 0

                    insert_query = """
                        INSERT INTO testing_table 
                        (Board_ID, Station, Test, Status, Signature, Time, WIP, Active, Unique_Identifier)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """
                    for bid in scanned:
                        cursor.execute(insert_query, (
                            bid, station, test, status, signature, now, wip, active, uid
                        ))

                    conn.commit()
                    last_logged = f"Boards logged: {', '.join(scanned)} (UID {uid})"

                session['scanned_boards'] = []
                session.modified = True

            except mysql.connector.Error as err:
                error = f"MySQL Error: {err}"
            finally:
                if conn.is_connected():
                    cursor.close()
                    conn.close()

    return render_template('active_register.html',
        last_logged=last_logged,
        scanned=session.get('scanned_boards', []),
        error=error,
        bonepile=session.get('bonepile_state', '0'),
        location_code=session.get('location_code', ''),
        location_letter=session.get('location_letter', '')
    )

def get_product_info_from_excel(board_id):
    product_number = ""
    product_description = ""
    client = ""

    try:
        excel_path = os.path.join(os.path.dirname(__file__), 'SFC1.xlsx')
        df = pd.read_excel(excel_path, engine='openpyxl')
        work_order = board_id[2:6]

        for _, row in df.iterrows():
            if str(row[4]).strip() == work_order:
                product_number = str(row[6]).strip() if not pd.isna(row[6]) else ""
                product_description = str(row[7]).strip() if not pd.isna(row[7]) else ""
                client = str(row[9]).strip() if not pd.isna(row[9]) else ""
                break
    except Exception as e:
        print(f"Excel lookup failed: {e}")

    return product_number, product_description, client

@app.route('/track', methods=['GET', 'POST'])
def track_board():
    board_status_message = None
    wip_count = 0
    active_count = 0
    bone_pile_count = 0
    unique_id = None
    same_batch_boards = []
    linked_data = {}
    input_board = None
    different_part_boards = []  # ✅ Add this new list

    product_number = ""
    product_description = ""
    client = ""

    if request.method == 'POST':
        input_board = request.form.get('board_id')
        if input_board:
            product_number, product_description, client = get_product_info_from_excel(input_board)

            conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor()

            cursor.execute("""
                SELECT Unique_Identifier FROM testing_table
                WHERE Board_ID = %s
                ORDER BY Time DESC LIMIT 1
            """, (input_board,))
            uid_result = cursor.fetchone()

            if uid_result:
                unique_id = uid_result[0]
                cursor.execute("""
                    SELECT Active, WIP FROM testing_table
                    WHERE Unique_Identifier = %s
                    ORDER BY Time DESC LIMIT 1
                """, (unique_id,))
                status_result = cursor.fetchone()

                if status_result:
                    active, wip = status_result
                    active_text = "A Dead Board(☠️)" if active == 1 else "An Active Board(⚡)"
                    wip_text = "not in the W.I.P." if wip == 1 else "the W.I.P."
                    board_status_message = f"Serial Number {input_board} is from a {active_text} in {wip_text}."
                else:
                    board_status_message = f"Could not find status for Unique Identifier: {unique_id}"

                # Get other serials in the batch
                cursor.execute("""
                    SELECT DISTINCT Board_ID FROM testing_table
                    WHERE Unique_Identifier = %s AND Board_ID != %s
                """, (unique_id, input_board))
                same_batch_boards = [row[0] for row in cursor.fetchall()]

                # ✅ NEW: Check if any have different part numbers
                for board in same_batch_boards:
                    other_pn, other_desc, other_client = get_product_info_from_excel(board)
                    if other_pn and other_pn != product_number:
                        different_part_boards.append({
                            'board_id': board,
                            'product_number': other_pn,
                            'product_description': other_desc,
                            'client': other_client
                        })

                # Get linked board groups
                cursor.execute("""
                    SELECT * FROM board_dictionary
                    WHERE %s IN (uid_1, uid_2, uid_3, uid_4, uid_5, uid_6, uid_7, uid_8, uid_9, uid_10,
                                 uid_11, uid_12, uid_13, uid_14, uid_15)
                """, (unique_id,))
                dict_row = cursor.fetchone()

                if dict_row:
                    all_uids = [uid for uid in dict_row[1:] if uid]
                    for uid in all_uids:
                        cursor.execute("""
                            SELECT DISTINCT Board_ID FROM testing_table WHERE Unique_Identifier = %s
                        """, (uid,))
                        linked_data[uid] = [r[0] for r in cursor.fetchall()]
            else:
                board_status_message = f"Serial Number {input_board} not found."

            cursor.close()
            conn.close()

    # Count stats (runs always)
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT COUNT(DISTINCT t1.Unique_Identifier)
        FROM testing_table t1
        JOIN (
            SELECT Unique_Identifier, MAX(Time) AS max_time
            FROM testing_table
            GROUP BY Unique_Identifier
        ) t2 ON t1.Unique_Identifier = t2.Unique_Identifier AND t1.Time = t2.max_time
        WHERE t1.WIP = 0
    """)
    wip_count = cursor.fetchone()[0]

    cursor.execute("""
        SELECT COUNT(DISTINCT t1.Unique_Identifier)
        FROM testing_table t1
        JOIN (
            SELECT Unique_Identifier, MAX(Time) AS max_time
            FROM testing_table
            GROUP BY Unique_Identifier
        ) t2 ON t1.Unique_Identifier = t2.Unique_Identifier AND t1.Time = t2.max_time
        WHERE t1.Active = 0 AND t1.WIP = 0
    """)
    active_count = cursor.fetchone()[0]

    cursor.execute("""
        SELECT COUNT(DISTINCT t1.Unique_Identifier)
        FROM testing_table t1
        JOIN (
            SELECT Unique_Identifier, MAX(Time) AS max_time
            FROM testing_table
            GROUP BY Unique_Identifier
        ) t2 ON t1.Unique_Identifier = t2.Unique_Identifier AND t1.Time = t2.max_time
        WHERE t1.Active = 1 AND t1.WIP = 0
    """)
    bone_pile_count = cursor.fetchone()[0]

    cursor.close()
    conn.close()

    return render_template('Tracking_page.html',
        board_status_message=board_status_message,
        wip_count=wip_count,
        active_count=active_count,
        bone_pile_count=bone_pile_count,
        unique_id=unique_id,
        same_batch_boards=same_batch_boards,
        linked_data=linked_data,
        input_board=input_board,
        product_number=product_number,
        product_description=product_description,
        client=client,
        different_part_boards=different_part_boards  # ✅ Pass to template
    )
@app.route('/tracking_data')
def tracking_data():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()

    # Get all logs sorted by time
    cursor.execute("""
        SELECT Unique_Identifier, DATE(Time), Active, WIP
        FROM testing_table
        ORDER BY Time ASC
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    latest_state = {}  # UID -> (Active, WIP)
    counts_per_day = {}
    current_day = None
    last_snapshot = {'wip': 0, 'active': 0, 'bone': 0}

    for uid, log_date, active, wip in rows:
        if current_day is None:
            current_day = log_date

        # Fill in all days between current and next log date
        while current_day < log_date:
            counts_per_day[str(current_day)] = last_snapshot.copy()
            current_day += timedelta(days=1)

        # Update latest state
        latest_state[uid] = (active, wip)

        # Recount based on latest known state
        snapshot = {'wip': 0, 'active': 0, 'bone': 0}
        for a, w in latest_state.values():
            if w == 0:
                snapshot['wip'] += 1
                if a == 0:
                    snapshot['active'] += 1
                else:
                    snapshot['bone'] += 1
        last_snapshot = snapshot

    # Record final day
    if current_day:
        counts_per_day[str(current_day)] = last_snapshot.copy()

    # Extract graph data
    dates = sorted(counts_per_day.keys())
    wip_values = [counts_per_day[d]['wip'] for d in dates]
    active_values = [counts_per_day[d]['active'] for d in dates]
    bone_values = [counts_per_day[d]['bone'] for d in dates]

    def calc_percent_change(data_list):
        if len(data_list) < 2:
            return 0
        prev = data_list[-2]
        curr = data_list[-1]
        if prev == 0:
            return 0 if curr == 0 else 100
        return round(((curr - prev) / prev) * 100, 1)

    return jsonify({
        'dates': dates,
        'wip': wip_values,
        'active': active_values,
        'bone': bone_values,
        'change_percent': {
            'wip': calc_percent_change(wip_values),
            'active': calc_percent_change(active_values),
            'bone': calc_percent_change(bone_values),
        }
    })

@app.route('/work_order_previous', methods=['GET', 'POST'])
def work_order_previous():
    error = None
    success = request.args.get('success')  # Get success message if redirected

    if request.method == 'POST':
        board_id = request.form['previous_board_id']
        db = get_db()
        cursor = db.cursor(dictionary=True)

        # Step 1: Get Unique Identifier from the latest log for this board_id
        cursor.execute("""
            SELECT Unique_Identifier 
            FROM testing_table 
            WHERE Board_ID = %s 
            ORDER BY ID DESC 
            LIMIT 1
        """, (board_id,))
        row = cursor.fetchone()

        if not row or not row["Unique_Identifier"]:
            cursor.close()
            db.close()
            error = "Board ID not found or missing Unique Identifier. Please try again."
            return render_template("work_order_previous.html", error=error)

        unique_identifier = row["Unique_Identifier"]

        # Step 2: Check latest log for this unique identifier
        cursor.execute("""
            SELECT WIP 
            FROM testing_table 
            WHERE Unique_Identifier = %s 
            ORDER BY ID DESC 
            LIMIT 1
        """, (unique_identifier,))
        latest_log = cursor.fetchone()

        cursor.close()
        db.close()

        if latest_log and latest_log["WIP"] == 1:
            error = "This serial number is either from a completed PCA or should be in shipment. Try another serial number."
            return render_template("work_order_previous.html", error=error)

        # If all checks passed, continue to the next page
        return redirect(url_for('work_order_new', unique_identifier=unique_identifier))

    return render_template("work_order_previous.html", error=error, success=success)

@app.route('/completed_data')
def completed_data():
    time_range = request.args.get('range', 'today')

    query_map = {
        "today": "DATE(Time) = CURDATE()",
        "1_week": "DATE(Time) >= CURDATE() - INTERVAL 7 DAY",
        "1_month": "DATE(Time) >= CURDATE() - INTERVAL 30 DAY",
        "3_months": "DATE(Time) >= CURDATE() - INTERVAL 90 DAY",
    }

    condition = query_map.get(time_range, "DATE(Time) = CURDATE()")

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()
    cursor.execute(f"""
        SELECT COUNT(*) FROM (
            SELECT t1.Unique_Identifier
            FROM testing_table t1
            JOIN (
                SELECT Unique_Identifier, MAX(Time) AS max_time
                FROM testing_table
                WHERE {condition}
                GROUP BY Unique_Identifier
            ) t2 ON t1.Unique_Identifier = t2.Unique_Identifier AND t1.Time = t2.max_time
            WHERE t1.WIP = 1
        ) AS sub;
    """)
    result = cursor.fetchone()[0]
    cursor.close()
    conn.close()

    return jsonify({'count': result})

@app.route('/work_order_new/<unique_identifier>', methods=['GET'])
def work_order_new(unique_identifier):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    
    # Fetch all Board_IDs for the same unique identifier
    cursor.execute(
        "SELECT DISTINCT Board_ID FROM testing_table WHERE Unique_Identifier = %s ORDER BY Board_ID",
        (unique_identifier,)
    )

    board_rows = cursor.fetchall()
    existing_board_ids = [row["Board_ID"] for row in board_rows]

    cursor.close()
    db.close()
    
    return render_template(
        "work_order_new.html",
        unique_identifier=unique_identifier,
        existing_board_ids=existing_board_ids
    )

@app.route("/submit_new_wo", methods=["POST"])
def submit_new_wo():
    new_board_id = request.form["new_board_id"]
    unique_identifier = request.form["unique_identifier"]

    db = get_db()
    cursor = db.cursor(dictionary=True)

    cursor.execute(
        "SELECT WIP, Active FROM testing_table WHERE Unique_Identifier = %s ORDER BY ID DESC LIMIT 1",
        (unique_identifier,)
    )
    last = cursor.fetchone()

    if not last:
        cursor.close()
        db.close()
        return "No existing logs found to copy WIP and Active values from.", 400

    cursor.execute("""
        INSERT INTO testing_table 
        (Board_ID, Unique_Identifier, signature, Time, station, Test, Status, WIP, Active)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        new_board_id,
        unique_identifier,
        None,
        datetime.now(),
        "assign WO",
        "new WO",
        0,
        last["WIP"],
        last["Active"]
    ))

    db.commit()
    cursor.close()
    db.close()

    message = f"Logged serial number {new_board_id} successfully to board {unique_identifier}."
    return redirect(url_for("work_order_previous", success=message))

@app.route('/retire', methods=['GET', 'POST'])
def retire():
    message = ''
    success = False

    if request.method == 'POST':
        board_id = request.form.get('board_id')

        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        # Get the latest log entry for the provided Board ID
        cursor.execute("""
            SELECT unique_identifier, active 
            FROM testing_table 
            WHERE board_id = %s 
            ORDER BY time DESC 
            LIMIT 1
        """, (board_id,))
        result = cursor.fetchone()

        if not result:
            message = "Board ID not found. Please register the board first."
        else:
            unique_identifier = result['unique_identifier']
            active = result['active']

            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            cursor.execute("""
                INSERT INTO testing_table (
                    board_id, unique_identifier, active, wip, status, station, test, time
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                board_id, unique_identifier, active, 1, 0,
                'Board Life', 'Retire', now
            ))

            conn.commit()
            message = f"Successfully retired board {board_id}."
            success = True

        cursor.close()
        conn.close()

    return render_template('retire.html', message=message, success=success)

@app.route('/revive', methods=['GET', 'POST'])
def revive():
    message = ''
    success = False

    if request.method == 'POST':
        board_id = request.form.get('board_id')

        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        # Get the latest log entry for the provided Board ID
        cursor.execute("""
            SELECT unique_identifier, active 
            FROM testing_table 
            WHERE board_id = %s 
            ORDER BY time DESC 
            LIMIT 1
        """, (board_id,))
        result = cursor.fetchone()

        if not result:
            message = "Board ID not found. Please register the board first."
        else:
            unique_identifier = result['unique_identifier']
            active = result['active']

            # Check if the latest log of the unique identifier has WIP = 1
            cursor.execute("""
                SELECT wip FROM testing_table
                WHERE unique_identifier = %s
                ORDER BY time DESC
                LIMIT 1
            """, (unique_identifier,))
            wip_result = cursor.fetchone()

            if not wip_result or wip_result['wip'] == 0:
                message = "This board or batch is already on the floor. Cannot revive unless it has been retired already."
            else:
                now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

                cursor.execute("""
                    INSERT INTO testing_table (
                        board_id, unique_identifier, active, wip, status, station, test, time
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    board_id, unique_identifier, active, 0, 0,
                    '', 'Revive', now
                ))

                conn.commit()
                message = f"Revived Serial Number: {board_id} Unique Identifier {unique_identifier}"
                success = True

        cursor.close()
        conn.close()

    return render_template('revive.html', message=message, success=success)

@app.route('/combine_boards', methods=['GET', 'POST'])
def combine_boards():
    success_message = None
    error_message = None

    if request.method == 'POST':
        board_input = request.form.get('board_ids')
        if not board_input:
            error_message = "Please enter board IDs."
        else:
            board_ids = [b.strip() for b in board_input.replace('\n', ',').split(',') if b.strip()]
            conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor()

            # Fetch unique identifiers for these boards
            format_strings = ','.join(['%s'] * len(board_ids))
            cursor.execute(f"""
                SELECT DISTINCT Unique_Identifier 
                FROM testing_table 
                WHERE Board_ID IN ({format_strings})
            """, board_ids)

            unique_ids = [row[0] for row in cursor.fetchall()]
            if not unique_ids:
                error_message = "No unique identifiers found for given board IDs."
            else:
                # Pad or trim to 15
                unique_ids = unique_ids[:15] + [None] * (15 - len(unique_ids))

                # Generate full_board_name as "BoardGroup_X" where X is max + 1
                cursor.execute("SELECT MAX(full_board_name) FROM board_dictionary")
                last_id = cursor.fetchone()[0] or 0
                new_name = f"{last_id + 1}"

                cursor.execute(f"""
                    INSERT INTO board_dictionary (
                        full_board_name, {','.join([f'uid_{i+1}' for i in range(15)])}
                    ) VALUES (
                        %s, {','.join(['%s'] * 15)}
                    )
                """, [new_name] + unique_ids)

                conn.commit()
                success_message = f"Successfully added as {new_name}."

            cursor.close()
            conn.close()

    return render_template("combine_boards.html",
                           success_message=success_message,
                           error_message=error_message)

@app.route('/update', methods=['GET', 'POST'])
def update_board():
    message = None
    error = None

    if request.method == 'POST':
        board_id = request.form.get('board_id', '').strip()
        action = request.form.get('action')  # 'bonepile' or 'retire'
        print("Form action received:", action)
        location_code = request.form.get('location_code', '').strip()
        location_letter = request.form.get('location_letter', '').strip()
        if action in ['bonepile', 'active']:
            if not location_code or not location_letter:
                error = "Please provide both Shelf ID and a letter location."
                return render_template("update.html", message=message, error=error)
            location_combined = location_code + location_letter

        elif action == 'other':
            other_option = request.form.get('other_option')
            if not other_option:
                error = "Please select a rework option."
                return render_template("update.html", error=error)

            comment = "Rework"  # Clear or default

            location_combined = other_option  # goes into Test column
            station = comment                 # goes into Station column
        else:
            location_combined = "Complete"
            station = "Update"

        if not board_id:
            error = "Please enter a serial number."
        elif not action:
            error = "Please select BonePile or Retire."
        else:
            try:
                conn = mysql.connector.connect(**db_config)
                cursor = conn.cursor(dictionary=True)

                # Step 1: Check if board_id appears under "Register" with multiple Unique_Identifiers
                cursor.execute("""
                    SELECT DISTINCT Unique_Identifier
                    FROM testing_table
                    WHERE Board_ID = %s AND Station = 'Register'
                """, (board_id,))
                unique_ids = cursor.fetchall()

                if len(unique_ids) > 1:
                    error = "This serial number is a duplicate, please scan another serial number on the same board."
                elif len(unique_ids) == 0:
                    error = "This board is not registered. Please register it first."
                else:
                    # Safe to continue: board_id maps to only one unique_identifier
                    unique_id = unique_ids[0]['Unique_Identifier']

                    # Get the latest log for that unique identifier
                    cursor.execute("""
                        SELECT * FROM testing_table
                        WHERE Unique_Identifier = %s
                        ORDER BY Time DESC LIMIT 1
                    """, (unique_id,))
                    latest_log = cursor.fetchone()

                    if not latest_log:
                        error = "Unable to retrieve the latest log for this board."
                    else:
                        current_active = latest_log['Active']
                        current_wip = latest_log['WIP']
                        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

                        if current_wip == 1:
                            if action == 'retire':
                                error = "This board is already retired."
                            else:
                                error = "This board is retired. You can't update it to Active or BonePile."
                        else:
                            if action in ['bonepile', 'retire', 'active', 'other']:
                                requested_active = 1 if action == 'bonepile' else current_active
                                requested_wip = 1 if action == 'retire' else current_wip
                                status_text = "retire" if action == 'retire' else "Update"
                                
                                if action == 'retire':
                                    requested_active = current_active
                                    requested_wip = 1
                                    station = 'Update'
                                    location_combined = "Complete"
                                    signature = "none"
                                elif action == 'bonepile':
                                    requested_active = 1
                                    requested_wip = current_wip
                                    station = 'Update'
                                    location_combined = "BonePile"
                                    signature = location_code + location_letter
                                elif action == 'active':
                                    requested_active = 0
                                    requested_wip = current_wip
                                    station = 'Update'
                                    location_combined = 'Bonepile Active'
                                    signature = location_code + location_letter
                                elif action == 'other':
                                    requested_active = current_active
                                    requested_wip = 1
                                   
                                    station = "Update"
                                    
                                    signature = other_option
                                    location_combined = "Rework"

                                cursor.execute("""
                                    INSERT INTO testing_table
                                    (Board_ID, Station, Test, Status, Signature, Time, WIP, Active, Unique_Identifier)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                                """, (
                                    board_id, station, location_combined, 0, signature, now,
                                    requested_wip, requested_active, unique_id
                                ))
                                conn.commit()

                                if action == 'retire':
                                    message = f"Board {board_id} completed successfully.<br><span class='alert-big'>REMOVE ORANGE STICKER</span>"
                                elif action == 'bonepile':
                                    message = f"Board {board_id} successfully updated to {location_combined}."
                                elif action == 'active':
                                    message = f"Board {board_id} successfully updated to Active Bonepile at location {signature}."
                                elif action == 'other':
                                    if other_option == 'Rework':
                                        message = f"Board {board_id} sent for Rework to {other_option}.<br><span class='alert-big'>REMOVE ORANGE STICKER</span>"
                                    else:
                                        message = f"Board {board_id} updated under {other_option} with comment '{comment}'.<br><span class='alert-big'>REMOVE ORANGE STICKER</span>"

            except mysql.connector.Error as err:
                error = f"MySQL Error: {err}"
            finally:
                if conn.is_connected():
                    cursor.close()
                    conn.close()

    return render_template("update.html", message=message, error=error)

if __name__ == '__main__':
    app.run(debug=True)
