from tests.conftest import BLACK_BOX

# Интеграционные тесты запускают приложение в процессе и работают с БД напрямую,
# поэтому в режиме «чёрного ящика» (BASE_URL) они не собираются.
collect_ignore_glob = ["test_*.py"] if BLACK_BOX else []
