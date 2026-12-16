static char a[1<<30];
int main(){volatile char*p=a;p[0]=1;}
