"""Short provider citation labels mapped exactly to executed stored facts."""
from copy import deepcopy


class References:
    def __init__(self):
        self.to_label={}
        self.to_fact={}

    def label(self,fact_id):
        if fact_id not in self.to_label:
            label='E'+str(len(self.to_label)+1).zfill(4)
            self.to_label[fact_id]=label
            self.to_fact[label]=fact_id
        return self.to_label[fact_id]

    def wire(self,result):
        value=deepcopy(result)
        for fact in value.get('facts',[]):
            fact['id']=self.label(fact['id'])
        return value

    def restore(self,answer):
        if not isinstance(answer,dict):return answer
        value=deepcopy(answer)
        for key in ('recommendations','risks','counterview'):
            items=value.get(key,[])
            items=[items] if isinstance(items,dict) else items
            if not isinstance(items,list):continue
            for item in items:
                if isinstance(item,dict) and isinstance(item.get('evidence'),list):
                    item['evidence']=[self.to_fact.get(x,x) if isinstance(x,str) else x for x in item['evidence']]
        return value
