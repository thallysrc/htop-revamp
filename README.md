# htop-revamp

Gerenciador de tarefas para Linux. Mostra quem está usando memória, processador e disco, por aplicativo e por container do Docker.

![Aba Aplicativos: lista de aplicativos com processador, memória e disco](imagens/aplicativos.png)

## Instalar

```sh
curl -fsSL https://raw.githubusercontent.com/thallysrc/htop-revamp/master/instalar.sh | sh
```

Não precisa de administrador. Depois, procure por **Gerenciador de tarefas** no menu ou rode `htop-revamp`. Se faltar alguma biblioteca, o instalador mostra o comando certo para a sua distribuição.

Para atualizar, rode o mesmo comando de novo. Para remover:

```sh
curl -fsSL https://raw.githubusercontent.com/thallysrc/htop-revamp/master/instalar.sh | sh -s -- --remover
```

Precisa de Python 3.11, GTK 4.14 e libadwaita 1.4, ou mais novos. É o que vem no Ubuntu 24.04, no Debian 13 e nas versões atuais de Fedora, Arch e openSUSE.

## O que ele mostra

**Aplicativos.** Os processos de um mesmo programa aparecem juntos, numa linha só. Dá para buscar, ordenar, ver as partes de cada um e fechar.

**Containers.** Quanto cada container do Docker ocupa na memória e no disco (swap), com botões para parar e ligar de novo.

![Aba Containers: memória e swap de cada container](imagens/containers.png)

**Desempenho.** O último minuto de memória, processador, disco e rede, dividido por aplicativo, com o que mudou e quanto tempo os programas passaram esperando por cada recurso.

![Aba Desempenho: gráfico do último minuto por aplicativo](imagens/desempenho.png)

## Como os números são medidos

- **Processador** é sempre a porcentagem da máquina inteira, de 0 a 100. O gasto de processos muito curtos, como os de uma compilação, vai para o programa que os criou.
- **Memória** não conta o cache de arquivos, que o Linux devolve quando precisa, e divide entre os processos o que eles compartilham. Por isso o valor é menor que o RES do `htop`.
- **Containers** somam memória e swap. O `docker stats` mostra só a memória.

## Limites

- A rede aparece só no total: separar por aplicativo exige administrador.
- O GNOME não informa quais programas têm janela aberta, então a divisão entre abertos e em segundo plano é aproximada.
- Para ver o nome dos containers e pará-los, seu usuário precisa ter acesso ao Docker (grupo `docker`).
- A interface está só em português.

## Desenvolver

```sh
git clone https://github.com/thallysrc/htop-revamp
cd htop-revamp
./htop-revamp
python3 -m unittest
```

## Licença

[GPL-3.0](LICENSE)
