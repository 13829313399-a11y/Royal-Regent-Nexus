'use strict';
function supplierKey(value){
  return value.normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
}
function supplierStem(key){
  return key.replace(/(?:股份有限公司|有限责任公司|有限公司)$/u,'')||key;
}
function matchesSupplier(name,query){
  const key=supplierKey(query);
  return supplierKey(name).includes(supplierStem(key));
}
function supplierScope(record){
  return record.factory||record.rating?.factory||'';
}
function confirmedNewSupplier(record){
  return record._newSupplier===record.supplier&&record._newSupplierScope===supplierScope(record);
}
