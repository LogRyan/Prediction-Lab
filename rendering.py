"""Retain canvas objects between frames; only apply actual geometry/text changes."""
class RetainedCanvas:
    def __init__(self,canvas):
        self.canvas=canvas;self.items={};self.callbacks={};self.scrollregion=None
    def __getattr__(self,name):return getattr(self.canvas,name)
    def begin(self):
        self.used=set();self.groups={};self.group('header')
    def group(self,key):
        self.current=key;self.index=0;self.groups[key]=[]
    def _item(self,kind,coords,options):
        key=(self.current,self.index);self.index+=1;self.used.add(key)
        old=self.items.get(key)
        if old is not None and (old[0]!=kind or old[3].keys()!=options.keys()):
            self.canvas.delete(old[1]);old=None
        if old is None:
            item=getattr(self.canvas,'create_'+kind)(*coords,**options)
            self.groups[self.current].append((item,True))
        else:
            item=old[1];self.groups[self.current].append((item,False))
            if old[2]!=coords:self.canvas.coords(item,*coords)
            changes={k:v for k,v in options.items() if old[3].get(k)!=v}
            if changes:self.canvas.itemconfigure(item,**changes)
        self.items[key]=(kind,item,coords,options)
        return item
    def create_text(self,*coords,**options):return self._item('text',coords,options)
    def create_rectangle(self,*coords,**options):return self._item('rectangle',coords,options)
    def create_line(self,*coords,**options):return self._item('line',coords,options)
    def configure(self,**kwargs):
        if kwargs=={'scrollregion':self.scrollregion}:return
        if 'scrollregion' in kwargs:self.scrollregion=kwargs['scrollregion']
        self.canvas.configure(**kwargs)
    def tag_bind(self,tag,event,callback):
        key=(tag,event)
        if key not in self.callbacks:
            self.canvas.tag_bind(tag,event,lambda e,k=key:self.callbacks[k](e))
        self.callbacks[key]=callback
    def end(self):
        for key in set(self.items)-self.used:
            self.canvas.delete(self.items.pop(key)[1])
        for values in self.groups.values():
            if any(created for _,created in values):
                for item,_ in values:self.canvas.tag_raise(item)
