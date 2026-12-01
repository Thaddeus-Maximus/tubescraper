# Copy this file to config.py and adjust. config.py is gitignored.

import os

server_location  = os.path.dirname(os.path.abspath(__file__))
library_location = '/srv/music'

base_url  = '/'
http_port = 8080
yesmode   = True

# HTTP Basic auth is OFF by default: this app is meant to sit behind a VPN.
# Set auth_enabled = True and fill in credentials to turn it back on.
auth_enabled = False
# auth_user     = 'me'
# auth_password = 'secret'

# Daily source check. Set auto_sync_enabled = False to only ever sync by hand.
auto_sync_enabled = True
auto_check_hours  = 24

# Where sources.json and library_state.json are kept.
# Defaults to server_location.
# data_dir = '/srv/tubescraper-data'
