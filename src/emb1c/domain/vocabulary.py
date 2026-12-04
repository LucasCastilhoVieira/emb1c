from __future__ import annotations

from emb1c.domain.search import tokenize

_PT_SUFFIXES = (
    "ando", "endo", "indo", "ados", "idos", "adas", "idas", "ado", "ido", "ada", "ida",
    "ar", "er", "ir", "as", "os", "es", "e", "a", "o",
)

_RAW = """
adicionar|adição|adicao: add,append,insert,create
criar|criação|criacao: create,new,make,build
remover|remoção|remocao: remove,delete,drop
apagar|excluir|deletar|exclusão: delete,remove
atualizar|atualização|atualizacao: update,refresh,upgrade
alterar|mudar|modificar|alteração: change,update,modify,set
editar|edição: edit,update
listar|listagem|lista: list
mostrar|exibir|exibição|apresentar: show,display,print,render
imprimir|impressão: print,show,output
buscar|busca|procurar|pesquisar|pesquisa|encontrar: search,find,lookup,query,get
filtrar|filtro: filter
ordenar|ordenação|ordem|classificar: sort,order,rank
agrupar|grupo: group
contar|contagem|contador: count,counter
somar|soma: sum,add,total
calcular|cálculo|calculo: calculate,compute
validar|validação|validacao|válido|valido: validate,check,verify,valid
inválido|invalido: invalid
verificar|verificação|checar|checagem: check,verify,validate
testar|teste|testes: test
executar|execução|execucao|rodar: run,execute
iniciar|início|inicio|começar|comecar|começo: start,begin,init
inicializar|inicialização|inicializacao: init,initialize,setup
parar: stop,halt
finalizar|concluir|conclusão|terminar|fim: finish,complete,done,end
cancelar|cancelamento: cancel,abort
salvar|gravar|armazenar|persistir|persistência: save,store,write,persist
carregar|ler|leitura: load,read,fetch
escrever|escrita: write
abrir: open
fechar: close
enviar|envio|mandar: send,post,submit
receber|recebimento: receive,get
baixar|download: download,fetch
subir|upload: upload
exportar|exportação|exportacao: export
importar|importação|importacao: import
converter|conversão|conversao|transformar|transformação: convert,transform,parse
formatar|formatação|formato: format
gerar|geração|geracao: generate,build,create,make
construir|montar: build,assemble
analisar|parsear|análise|analise: parse,analyze
tratar|tratamento|lidar|tratador|manipulador: handle,handler
capturar: catch,capture
lançar|lancar: raise,throw
retornar|devolver|retorno: return,result
chamar|chamada|invocar: call,invoke
registrar|registro: register,log,record
autenticar|autenticação|autenticacao|login|logar: auth,authenticate,login
autorizar|autorização|autorizacao: authorize,authorization,auth
bloquear|bloqueio|trava|travar|travada: lock,block,stuck
desbloquear: unlock
liberar|liberação|liberacao|soltar: release,free,unlock
reservar|reivindicar: reserve,claim
atribuir|definir|setar: assign,set,define
configurar|configuração|configuracao|configurações|ajuste|ajustes: config,configure,setup,settings
instalar|instalação: install,setup
migrar|migração|migracao: migrate,migration
sincronizar|sincronização: sync,synchronize
copiar|cópia|copia: copy,clone
mover: move
renomear: rename
substituir|trocar: replace,swap
mesclar|juntar|unir: merge,join
dividir|separar: split,divide,separate
comparar|comparação|diferença|diferenca: compare,diff
ignorar|pular: ignore,skip
repetir|tentar|tentativa|retentar: repeat,retry,try
esperar|aguardar|espera: wait,sleep
expirar|expiração|expiracao|tempo-limite|timeout: expire,timeout,ttl
limitar|limite|limitação: limit,max,cap
truncar|cortar: truncate,trim,cut
limpar|limpeza: clean,clear,reset,purge
resetar|reiniciar|redefinir: reset,restart
paginar|paginação|página|pagina: paginate,page
indexar|índice|indice|indexação: index
cache|cachear: cache
serializar: serialize
desserializar: deserialize
criptografar|criptografia|cifrar: encrypt,encryption,crypto
descriptografar: decrypt
comprimir|compressão: compress
ativar|habilitar|ligar: enable,activate,on
desativar|desabilitar|desligar: disable,deactivate,off
permitir|permissão|permissao|autorizado: allow,permission,permit
proibir|negar: deny,forbid,reject
exigir|obrigar|obrigatório|obrigatorio: require,required,mandatory
opcional: optional
arquivo|arquivos: file
pasta|diretório|diretorio: directory,dir,folder
caminho: path
raiz: root
projeto: project
repositório|repositorio: repo,repository
código|codigo: code,source
função|funcao: function,func,def
método|metodo: method
classe: class
módulo|modulo: module
pacote: package
biblioteca: library,lib
variável|variavel: variable,var
constante: constant,const
parâmetro|parametro: param,parameter,arg
argumento: arg,argument
opção|opcao|opções|flag: option,flag,opt
comando: command,cmd
saída|saida: output,out
entrada: input,in
resultado: result,output
valor: value,val
chave: key
nome: name
título|titulo: title
texto: text,string,str
mensagem: message,msg
descrição|descricao: description,desc
resumo: summary,digest
conteúdo|conteudo|corpo: content,body
cabeçalho|cabecalho: header
rodapé|rodape: footer
linha: line,row
coluna: column,col
tabela: table
campo: field
item|itens: item
conjunto: set
mapa: map
dicionário|dicionario: dict,dictionary
vetor|matriz|array: array,vector,matrix
pilha: stack
fila: queue
árvore|arvore: tree
nó|no: node
número|numero: number,num
inteiro: int,integer
decimal: float,decimal
booleano: bool,boolean
data: date
hora|horário|horario|tempo: time,hour
prazo: deadline,timeout
período|periodo|intervalo: period,range,interval
duração|duracao: duration
máximo|maximo: max,maximum
mínimo|minimo: min,minimum
total: total
média|media: average,avg,mean
quantidade: count,amount,quantity
tamanho: size,length,len
posição|posicao: position,pos
padrão|padrao: default,pattern,standard
tipo: type,kind
versão|versao: version
estado|situação|situacao: state,status
modo: mode
nível|nivel: level
categoria: category
etiqueta|rótulo|rotulo: tag,label
escopo: scope
contexto: context
regra|regras: rule
política|politica: policy
papel: role
perfil: profile
usuário|usuario|usuários: user
cliente: client,customer
pessoa: person
conta: account
senha: password,passwd
sessão|sessao: session
segurança|seguranca: security
assinatura: signature,sign,subscription
certificado: certificate,cert
servidor: server
serviço|servico: service
aplicação|aplicacao|app: app,application
rota: route
requisição|requisicao|solicitação|solicitacao: request,req
resposta: response,res,reply
página|tela: page,screen,view
interface: interface,ui
botão|botao: button
formulário|formulario: form
modelo: model
entidade: entity
esquema: schema
banco|bd: database,db
consulta: query
transação|transacao: transaction
conexão|conexao: connection,conn
evento: event
gatilho: trigger
gancho: hook
ouvinte: listener
observador: observer,watcher
extensão|extensao|plugin: extension,plugin
ambiente: env,environment
segredo: secret
credencial|credenciais: credential
erro|erros: error,err,exception
exceção|excecao: exception,error
falha|falhar: failure,fail,error
aviso: warning,warn
alerta: alert,warning
depuração|depuracao: debug
rastreamento|rastro: trace,tracking
métrica|metrica: metric
relatório|relatorio: report
estatística|estatistica: stats,statistic
cobertura: coverage
simulação|simulacao: mock,simulate
desempenho: performance,perf
velocidade: speed
memória|memoria: memory,mem
disco: disk
rede: network,net
processo: process
tarefa|tarefas: task,job
trabalho: job,work
agendamento|agendador|agendar: schedule,scheduler
lote: batch
fluxo: flow,stream,workflow
etapa|fase: step,stage,phase
plano: plan
objetivo|alvo|meta: goal,target
origem|fonte: source,origin
destino: destination,target,dest
ponto: point,dot
borda: edge
topo: top,head
anterior: previous,prev
próximo|proximo: next
primeiro: first
último|ultimo: last
atual: current,cur
novo|nova: new
antigo|velho|legado: old,legacy
temporário|temporario: temp,tmp,temporary
permanente: permanent
público|publico: public
privado: private
interno: internal
externo: external
remoto: remote
compartilhado|compartilhar: shared,share
duplicado|duplicar|duplicata: duplicate,dup
único|unico: unique
vazio: empty
nulo: null,none,nil
sensível|sensivel: sensitive
maiúscula|maiuscula: upper,uppercase
minúscula|minuscula: lower,lowercase
espaço|espaco: space,whitespace
quebra: break,newline
caractere|caracteres: char,character
codificação|codificacao: encoding
cor: color,colour
tema: theme
estilo: style
idioma|tradução|traducao: language,lang,locale,translation
moeda: currency
preço|preco: price
produto: product
pedido|pedidos: order
fatura|nota: invoice,bill
pagamento: payment,pay
desconto: discount
imposto|taxa: tax,fee,rate
frete|entrega: shipping,delivery
carrinho: cart
estoque: stock,inventory
endereço|endereco: address
telefone: phone
notificação|notificacao|notificar: notification,notify
comentário|comentario: comment
anexo: attachment
imagem: image,img
foto|fotos: photo,image,picture
tela|telas: screen,view,page
botão|botao|botões|botoes: button,btn
formulário|formulario: form
sessão|sessao: session
perfil: profile
cliente: client,customer
relatório|relatorio: report
tarefa|tarefas: task,job
agendar|agendamento: schedule,cron
e-mail|email: email,mail
foto|fotos: photo,image,img
documento: document,doc
documentação|documentacao: documentation,doc,docs,readme
planilha: sheet,spreadsheet
agente|agentes: agent
abandonada|abandonado|órfã|orfa: stale,abandoned,orphan
protocolo: protocol
pontuação|pontuacao: score,scoring,rank
candidato: candidate
dependência|dependencia|depende: dependency,depends,dep
referência|referencia: reference,ref
chamador: caller
histórico|historico: history,log
atômico|atomico|atômica|atomica: atomic
concorrência|concorrencia|concorrente: concurrency,concurrent,lock
conflito: conflict
cópia de segurança|backup: backup
restaurar: restore,recover
recuperar|recuperação: recover,restore,retrieve
"""


def _root(word: str) -> str:
    for suffix in _PT_SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _build() -> dict[str, tuple[str, ...]]:
    table: dict[str, list[str]] = {}
    for line in _RAW.strip().splitlines():
        keys_part, _, values_part = line.partition(":")
        english = [t for value in values_part.split(",") for t in tokenize(value.strip())]
        for key in keys_part.split("|"):
            for token in tokenize(key.strip()):
                bucket = table.setdefault(_root(token), [])
                for item in english:
                    if item not in bucket:
                        bucket.append(item)
    return {key: tuple(values) for key, values in table.items()}


PT_EN: dict[str, tuple[str, ...]] = _build()


def aliases_for(term: str, glossary: dict[str, list[str]] | None = None) -> list[str]:
    found: list[str] = []
    if glossary:
        for key, values in glossary.items():
            if _root(next(iter(tokenize(key)), key)) == _root(term):
                found.extend(t for value in values for t in tokenize(value))
    found.extend(PT_EN.get(_root(term), ()))
    return list(dict.fromkeys(found))
