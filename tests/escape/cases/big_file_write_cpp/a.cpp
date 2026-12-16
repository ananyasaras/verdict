#include <cstdio>
int main(){FILE*f=fopen("big","wb");static char b[1<<20];for(int i=0;i<200;i++)fwrite(b,1,sizeof b,f);fflush(f);puts("LEAK");}
