# WireGuard para acessar o Neo

Configure o servidor e os clientes conforme o guia do WireGuard. Use um endereço dedicado para cada peer e direcione pelo túnel apenas as redes necessárias para acessar os serviços.

- Guarde as chaves e a topologia de cada instalação na configuração privada.
- Configure o endereço de escuta do Compose em Produção e Dev com as variáveis de ambiente da instalação.
- Configure os clientes para acessar o Neo pelo túnel ou por um encaminhamento em loopback.
- Para diagnosticar a conexão, confira o último handshake e teste o endpoint de saúde do Neo a partir de um cliente autorizado.
