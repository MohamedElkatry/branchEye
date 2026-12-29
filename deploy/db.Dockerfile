FROM postgres:18
COPY --chmod=755 init-roles.sh /docker-entrypoint-initdb.d/10-brancheye-roles.sh
