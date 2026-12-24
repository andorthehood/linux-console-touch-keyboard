/* gcc -O3 -ffast-math train/fit.c -lopenblas -lm -o fit
   OPENBLAS_NUM_THREADS=1 ./fit corpus.bin keyboard.gru 3000 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <math.h>
#include <string.h>
#include <time.h>
#include "model.h"

extern void cblas_sgemm(int,int,int,int,int,int,float,const float*,int,
                        const float*,int,float,float*,int);
enum {B=48, T=32, M=T*B, N=sizeof(Model)/sizeof(float)};
static union Weights { Model m; float a[N]; } params, grad, moment, squares;
#define P params.m
#define D grad.m
static unsigned char data[10000000], x[T+1][B];
static float h[T+1][B][H], gates[T][B][G], pre[T][B][G], logit[T][B][V];
static float dh[T+1][B][H], delta[T][B][G];
static uint32_t seed=353;
static uint32_t random32(void) {
    seed ^= seed<<13; seed ^= seed>>17; seed ^= seed<<5; return seed;
}
static void mul(int a, int b, int m,int n,int k, void *u,void *v,void *w,int add) {
    cblas_sgemm(101,111+a,111+b,m,n,k,1,u,a?m:k,v,b?k:n,add,w,n);
}
static double step(int len,float lr) {
    for(int b=0;b<B;b++){
        size_t start=random32()%(len-T);
        for(int t=0;t<=T;t++) x[t][b]=data[start+t];
    }
    for(int t=0;t<T;t++){
        mul(0,0,B,G,H,h[t],P.recurrent,pre[t],0);
        for(int b=0;b<B;b++){
            float *e=P.embed[x[t][b]],*u=pre[t][b],*g=gates[t][b];
            for(int j=0;j<2*H;j++) g[j]=1.f/(1.f+expf(-e[j]-u[j]));
            for(int j=0;j<H;j++){
                float n=2.f/(1.f+expf(-2.f*(e[j+2*H]+g[j]*u[j+2*H])))-1.f;
                g[j+2*H]=n;
                h[t+1][b][j]=n+g[j+H]*(h[t][b][j]-n);
            }
        }
    }
    mul(0,0,M,V,H,h[1],P.out,logit,0);
    memset(&grad,0,sizeof(grad));
    double loss=0;
    for(int t=0;t<T;t++)for(int b=0;b<B;b++){
        float *s=logit[t][b],sum=0;
        for(int j=0;j<V;j++){s[j]=expf(s[j]+P.bias[j]);sum+=s[j];}
        int next=x[t+1][b];
        loss-=logf(s[next]/sum);
        for(int j=0;j<V;j++){
            s[j]=s[j]/sum-(j==next);
            D.bias[j]+=s[j];
        }
    }
    mul(1,0,H,V,M,h[1],logit,D.out,0);
    mul(0,1,M,H,V,logit,P.out,dh[1],0);
    for(int t=T-1;t>=0;t--){
        for(int b=0;b<B;b++){
            float *g=gates[t][b],*d=delta[t][b],*de=D.embed[x[t][b]];
            for(int i=0;i<H;i++){
                float r=g[i],z=g[i+H],n=g[i+2*H],a=dh[t+1][b][i];
                float dn=a*(1.f-z)*(1.f-n*n);
                d[i]=dn*pre[t][b][i+2*H]*r*(1.f-r);
                d[i+H]=a*(h[t][b][i]-n)*z*(1.f-z);
                d[i+2*H]=dn*r;
                de[i]+=d[i]; de[i+H]+=d[i+H]; de[i+2*H]+=dn;
                if(t) dh[t][b][i]+=a*z;
            }
        }
        if(t) mul(0,1,B,H,G,delta[t],P.recurrent,dh[t],1);
    }
    mul(1,0,H,G,M,h[0],delta,D.recurrent,0);
    for(int i=0;i<N;i++){
        float g=grad.a[i]/M;
        moment.a[i]=.9f*moment.a[i]+.1f*g;
        squares.a[i]=.99f*squares.a[i]+.01f*g*g;
        params.a[i]-=lr*moment.a[i]/(sqrtf(squares.a[i])+1e-7f);
    }
    return loss/M;
}
int main(int argc,char **argv){
    if(argc!=4)return 2;
    FILE *f=fopen(argv[1],"rb"); if(!f)return 3;
    int n=fread(data,1,sizeof data,f); fclose(f);
    if(n<=T)return 3;
    for(int i=0;i<n;i++)if(data[i]>=V)return 4;
    for(int i=0;i<N-V;i++)params.a[i]=(random32()/(float)UINT32_MAX-.5f)*.38f;
    const int steps=atoi(argv[3]);
    double loss=0;
    for(int i=1;i<=steps;i++){
        loss+=step(n,i<=steps*.65?.008f:i<=steps*.9?.004f:.002f);
        if(i%100==0){
            printf("%d steps  loss %.4f  %.1fs CPU\n",i,loss/100,clock()/(double)CLOCKS_PER_SEC);
            fflush(stdout);loss=0;
        }
        if(i%500==0||i==steps){
            f=fopen(argv[2],"wb"); if(!f)return 5;
            if(fwrite(&params,1,sizeof params,f)!=sizeof params)return 6;
            if(fclose(f))return 7;
        }
    }
    return 0;
}
