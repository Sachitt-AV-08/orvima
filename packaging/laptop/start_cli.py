import sys

from orvima import cli, laptop

# Parts of Orvima start helpers as `<this program> -m <helper>`.
sys.exit(laptop.main() if sys.argv[1:2] == ["-m"] else cli.main())
