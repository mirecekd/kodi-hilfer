# proxy/test_config.py
"""config.load: precedence default < env < flag, booleans, ports, bad values. Run: python3 test_config.py"""
import config


def load(argv=(), **env):
    return config.load(list(argv), env)


d = load()
assert d["port"] == 3128 and d["ports"] is None and d["socks"] is None and d["lazy"] is True
assert d["buf_mb"] == 1024 and d["max_conn"] == 64 and d["bind"] is None and d["qdir"] is None

e = load(PORT="4000", LAZY="off", PORTS="80, 443,8080", SOCKS="1.2.3.4:5002", RATE_MBIT="0")
assert e["port"] == 4000 and e["lazy"] is False and e["ports"] == {80, 443, 8080}
assert e["socks"] == "1.2.3.4:5002" and e["rate_mbit"] == 0.0

f = load(["--port", "5000", "--stats", "no"], PORT="4000", STATS="yes")
assert f["port"] == 5000 and f["stats"] is False, "flag must beat env"

assert load(ALLOW="10.0.0.0/8,127.0.0.1/32")["allow"] == ["10.0.0.0/8", "127.0.0.1/32"]
for bad in ({"PORT": "abc"}, {"LAZY": "maybe"}, {"BUF_MB": "1.5"}):
    try:
        load(**bad)
    except SystemExit as ex:
        assert "bad value" in str(ex)
    else:
        raise AssertionError(f"{bad} should fail")
print("PASS")
