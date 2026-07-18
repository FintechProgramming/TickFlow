import sys
import time
import sqlite3
import pandas as pd
import MetaTrader5 as mt5
from datetime import datetime

# --- Initial Settings ---
SYMBOL = "GBPUSD_i"  # Enter your desired symbol here
DB_NAME = "mt5_m1_data.db"
MetaTraderPath = r"C:\Program Files\Alpari MT5\terminal64.exe"

def setup_database():
    """Create database and table if they don't exist"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Create table if not exists
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS m1_ticks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            candle_time TEXT,
            open_price REAL,
            high_price REAL,
            low_price REAL,
            close_price REAL,
            tick_volume INTEGER,
            bid REAL,
            ask REAL,
            spread REAL,
            db_insert_time TEXT
        )
    ''')
    conn.commit()
    
    # 👇 Migration: Remove today_trade_count column if exists
    cursor.execute("PRAGMA table_info(m1_ticks)")
    existing_columns = [row[1] for row in cursor.fetchall()]
    
    if 'today_trade_count' in existing_columns:
        print("🔧 Removing old column: today_trade_count")
        # SQLite doesn't support DROP COLUMN in older versions
        # Recreate table without the column
        cursor.execute('''
            CREATE TABLE m1_ticks_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                candle_time TEXT,
                open_price REAL,
                high_price REAL,
                low_price REAL,
                close_price REAL,
                tick_volume INTEGER,
                bid REAL,
                ask REAL,
                spread REAL,
                db_insert_time TEXT
            )
        ''')
        cursor.execute('''
            INSERT INTO m1_ticks_new 
            (id, symbol, candle_time, open_price, high_price, low_price, 
             close_price, tick_volume, bid, ask, spread, db_insert_time)
            SELECT id, symbol, candle_time, open_price, high_price, low_price,
                   close_price, tick_volume, bid, ask, spread, db_insert_time
            FROM m1_ticks
        ''')
        cursor.execute('DROP TABLE m1_ticks')
        cursor.execute('ALTER TABLE m1_ticks_new RENAME TO m1_ticks')
        conn.commit()
        print("✅ Column removed successfully")
    
    return conn

def get_last_record(cursor, symbol):
    """Get the last saved record for the symbol"""
    cursor.execute('''
        SELECT open_price, high_price, low_price, close_price, 
               tick_volume, bid, ask
        FROM m1_ticks
        WHERE symbol = ?
        ORDER BY id DESC
        LIMIT 1
    ''', (symbol,))
    return cursor.fetchone()

def has_data_changed(last_record, new_data, digits=5):
    """Check if any data has changed (with float precision handling)"""
    if last_record is None:
        return True
    
    last_open, last_high, last_low, last_close, last_volume, last_bid, last_ask = last_record
    new_open, new_high, new_low, new_close, new_volume, new_bid, new_ask = new_data
    
    def float_changed(a, b):
        return round(a, digits) != round(b, digits)
    
    return (
        float_changed(last_open, new_open) or
        float_changed(last_high, new_high) or
        float_changed(last_low, new_low) or
        float_changed(last_close, new_close) or
        last_volume != new_volume or
        float_changed(last_bid, new_bid) or
        float_changed(last_ask, new_ask)
    )

def main():
    conn = setup_database()
    cursor = conn.cursor()

    if not mt5.initialize():
        print(f"MetaTrader initialization failed: {mt5.last_error()}")
        sys.exit(1)

    symbol_info = mt5.symbol_info(SYMBOL)
    if symbol_info is None:
        print(f"Symbol {SYMBOL} not found.")
        mt5.shutdown()
        conn.close()
        sys.exit(1)
    
    if not symbol_info.visible:
        if not mt5.symbol_select(SYMBOL, True):
            print(f"Failed to enable symbol {SYMBOL}.")
            mt5.shutdown()
            conn.close()
            sys.exit(1)

    DIGITS = symbol_info.digits
    print(f"✅ Connection established. Symbol digits: {DIGITS}")
    print("⚡ Only saving when data changes (with precision handling).\n")

    try:
        while True:
            rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 0, 1)
            tick = mt5.symbol_info_tick(SYMBOL)

            if rates is not None and tick is not None and len(rates) > 0:
                df = pd.DataFrame(rates)
                
                candle_time_unix = df['time'][0]
                candle_time_readable = datetime.fromtimestamp(candle_time_unix).strftime('%Y-%m-%d %H:%M:%S')
                
                open_p = round(df['open'][0], DIGITS)
                high_p = round(df['high'][0], DIGITS)
                low_p = round(df['low'][0], DIGITS)
                close_p = round(df['close'][0], DIGITS)
                volume = int(df['tick_volume'][0])
                
                bid = round(tick.bid, DIGITS)
                ask = round(tick.ask, DIGITS)
                spread = round(ask - bid, DIGITS)
                insert_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

                last_record = get_last_record(cursor, SYMBOL)
                new_data = (open_p, high_p, low_p, close_p, volume, bid, ask)
                
                if has_data_changed(last_record, new_data, DIGITS):
                    cursor.execute('''
                        INSERT INTO m1_ticks 
                        (symbol, candle_time, open_price, high_price, low_price, close_price, 
                         tick_volume, bid, ask, spread, db_insert_time)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (SYMBOL, candle_time_readable, open_p, high_p, low_p, close_p, 
                          volume, bid, ask, spread, insert_time))
                    
                    conn.commit()
                    print(f"[{insert_time}] ✅ SAVED | Close: {close_p}")
                else:
                    print(f"[{insert_time}] ⏭️  SKIPPED | No change")
            else:
                print("⚠️ Market is closed or no data received.")

            time.sleep(1)

    except KeyboardInterrupt:
        print("\n⛔ Program stopped by user.")
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
    finally:
        conn.close()
        mt5.shutdown()
        print("✅ Connections closed successfully.")

if __name__ == "__main__":
    main()