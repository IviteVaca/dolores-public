// Primer arranque de MongoDB (idempotente). Se ejecuta con mongosh dentro de la red de mongod.
const rootPwd = process.env.MONGO_ROOT_PASSWORD;
const mongotPwd = process.env.MONGOT_PASSWORD;
const appPwd = process.env.MONGO_APP_PASSWORD;
if (!rootPwd || !mongotPwd || !appPwd) {
  throw new Error("faltan MONGO_ROOT_PASSWORD, MONGOT_PASSWORD o MONGO_APP_PASSWORD");
}

const base = "localhost:27017/admin?directConnection=true";
const conectarRoot = () => connect(`mongodb://root:${encodeURIComponent(rootPwd)}@${base}`);

let conn = null;
try {
  conn = conectarRoot();
  conn.runCommand({ ping: 1 });
  print("root ya existe");
} catch (e) {
  conn = null;
}

if (conn === null) {
  // Primera vez: aun no hay usuarios, asi que la excepcion de localhost permite iniciar el replica set y crear root.
  const sinAuth = connect(`mongodb://${base}`);
  let rsIniciado = true;
  try {
    sinAuth.adminCommand({ replSetGetStatus: 1 });
  } catch (e) {
    if (e.code !== 94) throw e; // 94 = NotYetInitialized
    rsIniciado = false;
  }
  if (!rsIniciado) {
    sinAuth.adminCommand({ replSetInitiate: { _id: "rs0", members: [{ _id: 0, host: "mongod:27017" }] } });
    print("replica set iniciado");
  }
  for (let i = 0; i < 60 && !sinAuth.hello().isWritablePrimary; i++) sleep(1000);
  if (!sinAuth.hello().isWritablePrimary) throw new Error("el nodo no llego a ser primario");
  sinAuth.getSiblingDB("admin").createUser({ user: "root", pwd: rootPwd, roles: [{ role: "root", db: "admin" }] });
  print("usuario root creado");
  conn = conectarRoot();
}

function asegurarUsuario(dbx, user, pwd, roles) {
  if (dbx.getUser(user)) {
    dbx.updateUser(user, { pwd, roles });
    print("usuario actualizado: " + user);
  } else {
    dbx.createUser({ user, pwd, roles });
    print("usuario creado: " + user);
  }
}

asegurarUsuario(conn.getSiblingDB("admin"), "mongotUser", mongotPwd, [{ role: "searchCoordinator", db: "admin" }]);
asegurarUsuario(conn.getSiblingDB("agencia"), "agencia_app", appPwd, [{ role: "readWrite", db: "agencia" }]);

db = conn;
load("/init-collections.js");
print("bootstrap terminado");
