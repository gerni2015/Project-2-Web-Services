// Une los 3 nodos en un replica set. Si ya esta hecho, no hace nada.
try {
  rs.status();
  print("replica set ya iniciado");
} catch (e) {
  if (e.codeName !== "NotYetInitialized") throw e;
  rs.initiate({
    _id: "rs0",
    members: [
      { _id: 0, host: "mongo1:27017", priority: 2 },
      { _id: 1, host: "mongo2:27017" },
      { _id: 2, host: "mongo3:27017" },
    ],
  });
}
for (let i = 0; i < 60; i++) {
  if (rs.status().members.some((m) => m.stateStr === "PRIMARY")) {
    print("replica set listo");
    quit(0);
  }
  sleep(1000);
}
print("no se ha elegido un nodo principal");
quit(1);
