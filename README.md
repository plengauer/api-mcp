# api-mcp
A repository for code that runs API MCPs

## Clients that only offer OAuth

Enter the server's `/mcp` URL, any client ID, and your API token as the client
secret. The token is handed back as the bearer token (see
[flask-oauth2bearer](https://github.com/plengauer/flask-oauth2bearer)).

An HTTP request to `/mcp` without a token is answered with `401`.
